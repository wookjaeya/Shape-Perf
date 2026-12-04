// Module-wide facts gathered before evaluation: call sites, names of local
// variables, API call ids and the index of memory writes.
#include "engine.h"

#include "llvm/Analysis/ConstantFolding.h"
#include "llvm/IR/Constants.h"
#include "llvm/IR/DebugInfo.h"
#include "llvm/IR/DebugInfoMetadata.h"
#include "llvm/IR/InstIterator.h"
#include "llvm/IR/IntrinsicInst.h"

using namespace llvm;

namespace resdep {

Engine::Engine(Module &M_, std::string modName_, std::map<std::string, ApiSpec> apis_, Bounds b)
    : M(M_), DL(M_.getDataLayout()), modName(std::move(modName_)), apis(std::move(apis_)), B(b) {}

static const Function *calleeOf(const CallBase *CB) {
  return dyn_cast<Function>(CB->getCalledOperand()->stripPointerCasts());
}

// C library functions that write through an argument. Everything else that
// is declared but not defined in the module is treated as "may write through
// any fixed pointer argument" unless it is listed as read-only below.
namespace {
enum class LibKind { Fmt, StrCopy, MemCopy, MemSet, ReadOnly };
struct LibFn {
  const char *name;
  LibKind kind;
  int dst;      // destination pointer argument
  int src;      // Fmt: format argument, StrCopy/MemCopy: source, MemSet: byte value (-1: zero)
  int firstArg; // Fmt: first formatted argument (-1: none available)
  int size;     // size argument or -1
};
const LibFn kLibFns[] = {
    {"snprintf", LibKind::Fmt, 0, 2, 3, 1},
    {"sprintf", LibKind::Fmt, 0, 1, 2, -1},
    {"vsnprintf", LibKind::Fmt, 0, 2, -1, 1},
    {"vsprintf", LibKind::Fmt, 0, 1, -1, -1},
    {"strncpy", LibKind::StrCopy, 0, 1, -1, 2},
    {"strcpy", LibKind::StrCopy, 0, 1, -1, -1},
    {"stpcpy", LibKind::StrCopy, 0, 1, -1, -1},
    {"stpncpy", LibKind::StrCopy, 0, 1, -1, 2},
    {"strlcpy", LibKind::StrCopy, 0, 1, -1, 2},
    {"strcat", LibKind::StrCopy, 0, 1, -1, -1},
    {"strncat", LibKind::StrCopy, 0, 1, -1, -1},
    {"strlcat", LibKind::StrCopy, 0, 1, -1, 2},
    {"memcpy", LibKind::MemCopy, 0, 1, -1, 2},
    {"memmove", LibKind::MemCopy, 0, 1, -1, 2},
    {"mempcpy", LibKind::MemCopy, 0, 1, -1, 2},
    {"memset", LibKind::MemSet, 0, 1, -1, 2},
    {"bzero", LibKind::MemSet, 0, -1, -1, 1},
    {"strlen", LibKind::ReadOnly, -1, -1, -1, -1},
    {"strnlen", LibKind::ReadOnly, -1, -1, -1, -1},
    {"strcmp", LibKind::ReadOnly, -1, -1, -1, -1},
    {"strncmp", LibKind::ReadOnly, -1, -1, -1, -1},
    {"strcasecmp", LibKind::ReadOnly, -1, -1, -1, -1},
    {"strncasecmp", LibKind::ReadOnly, -1, -1, -1, -1},
    {"memcmp", LibKind::ReadOnly, -1, -1, -1, -1},
    {"strchr", LibKind::ReadOnly, -1, -1, -1, -1},
    {"strrchr", LibKind::ReadOnly, -1, -1, -1, -1},
    {"strstr", LibKind::ReadOnly, -1, -1, -1, -1},
    {"memchr", LibKind::ReadOnly, -1, -1, -1, -1},
    {"atoi", LibKind::ReadOnly, -1, -1, -1, -1},
    {"atol", LibKind::ReadOnly, -1, -1, -1, -1},
    {"printf", LibKind::ReadOnly, -1, -1, -1, -1},
    {"puts", LibKind::ReadOnly, -1, -1, -1, -1},
    {"perror", LibKind::ReadOnly, -1, -1, -1, -1},
};
const LibFn *findLibFn(StringRef name) {
  for (const LibFn &f : kLibFns)
    if (name == f.name)
      return &f;
  return nullptr;
}
int64_t constArg(const CallBase *CB, int i) {
  if (i < 0 || (unsigned)i >= CB->arg_size())
    return -1;
  if (auto *CI = dyn_cast<ConstantInt>(CB->getArgOperand(i)))
    return CI->getSExtValue();
  return -1;
}
} // namespace

void Engine::collectLocals(const Function &F) {
  std::map<std::string, unsigned> used;
  unsigned tmp = 0;
  for (const Instruction &I : instructions(F)) {
    const auto *AI = dyn_cast<AllocaInst>(&I);
    if (!AI)
      continue;
    std::string name;
    LocalInfo li;
    auto decls = findDbgDeclares(const_cast<AllocaInst *>(AI));
    if (!decls.empty()) {
      const DbgDeclareInst *D = decls.front();
      if (const DILocalVariable *Var = D->getVariable())
        name = Var->getName().str();
      if (auto frag = D->getExpression()->getFragmentInfo()) {
        li.fragOff = frag->OffsetInBits / 8;
        if (li.fragOff)
          name += "@" + std::to_string(li.fragOff);
      }
    }
    if (name.empty())
      name = "tmp" + std::to_string(++tmp);
    unsigned n = ++used[name];
    if (n > 1)
      name += "#" + std::to_string(n);
    li.text = "local:" + F.getName().str() + ":" + name;
    locals[AI] = li;
  }
}

void Engine::addWrite(WEvent E, const Value *ptr) {
  PVs dsts = evalPtr(ptr, nullptr, B.maxDepth);
  for (PV &p : dsts) {
    if (!p.isAddr || p.a.base->kind == PBase::Opaque)
      continue;
    WEvent e = E;
    e.dst = p.a;
    windex[p.a.base->key].push_back(std::move(e));
  }
}

void Engine::collectWrites(const Function &F) {
  for (const Instruction &I : instructions(F)) {
    if (const auto *SI = dyn_cast<StoreInst>(&I)) {
      WEvent E;
      E.kind = WEvent::Store;
      E.inst = SI;
      E.val = SI->getValueOperand();
      E.size = DL.getTypeStoreSize(SI->getValueOperand()->getType());
      addWrite(E, SI->getPointerOperand());
      continue;
    }
    const auto *CB = dyn_cast<CallBase>(&I);
    if (!CB || isa<DbgInfoIntrinsic>(CB))
      continue;
    if (const auto *MT = dyn_cast<MemTransferInst>(CB)) {
      WEvent E;
      E.kind = WEvent::Copy;
      E.inst = CB;
      E.val = MT->getRawSource();
      E.size = constArg(CB, 2);
      E.fn = isa<MemMoveInst>(MT) ? "memmove" : "memcpy";
      addWrite(E, MT->getRawDest());
      continue;
    }
    if (const auto *MS = dyn_cast<MemSetInst>(CB)) {
      WEvent E;
      E.kind = WEvent::Memset;
      E.inst = CB;
      E.val = MS->getValue();
      E.size = constArg(CB, 2);
      E.fn = "memset";
      addWrite(E, MS->getRawDest());
      continue;
    }
    if (isa<IntrinsicInst>(CB))
      continue;
    const Function *G = calleeOf(CB);
    std::string name = G ? G->getName().str() : "";
    auto transform = bufferTransforms.find(name);
    if (transform != bufferTransforms.end()) {
      const BufferTransform &t = transform->second;
      if (std::max({t.dst, t.src, t.fallback, t.dstSize, t.srcSize}) < CB->arg_size()) {
        auto arg = [&](unsigned i) { return CB->getArgOperand(i); };
        if (arg(t.dst)->getType()->isPointerTy() && arg(t.src)->getType()->isPointerTy() &&
            arg(t.fallback)->getType()->isPointerTy() && arg(t.dstSize)->getType()->isIntegerTy() &&
            arg(t.srcSize)->getType()->isIntegerTy()) {
          WEvent E;
          E.kind = WEvent::BoundedString;
          E.inst = CB;
          E.fn = name;
          E.size = constArg(CB, t.dstSize);
          if (E.size != 0) {
            E.args = {arg(t.src), arg(t.fallback), arg(t.srcSize), arg(t.dstSize)};
            addWrite(E, arg(t.dst));
          }
          continue;
        }
      }
    }
    auto api = G ? apis.find(name) : apis.end();
    if (api != apis.end()) {
      std::set<unsigned> listed;
      for (const ApiArg &a : api->second.args) {
        listed.insert(a.index);
        if (a.role != "out" || a.index >= CB->arg_size())
          continue;
        WEvent E;
        E.kind = WEvent::ApiOut;
        E.inst = CB;
        E.arg = a.index;
        addWrite(E, CB->getArgOperand(a.index));
      }
      // Pointer arguments the model says nothing about may be written.
      unsigned fixed = CB->getFunctionType()->getNumParams();
      for (unsigned i = 0; i < CB->arg_size() && i < fixed; ++i) {
        if (listed.count(i) || !CB->getArgOperand(i)->getType()->isPointerTy())
          continue;
        WEvent E;
        E.kind = WEvent::Escape;
        E.inst = CB;
        E.arg = i;
        E.fn = name;
        addWrite(E, CB->getArgOperand(i));
      }
      continue;
    }
    if (G && !G->isDeclaration())
      continue; // writes inside the callee are indexed at its own stores
    if (const LibFn *L = G ? findLibFn(name) : nullptr) {
      if (L->kind == LibKind::ReadOnly || L->dst < 0 || (unsigned)L->dst >= CB->arg_size())
        continue;
      WEvent E;
      E.inst = CB;
      E.fn = name;
      E.size = constArg(CB, L->size);
      switch (L->kind) {
      case LibKind::Fmt:
        E.kind = WEvent::Fmt;
        if (L->src >= 0 && (unsigned)L->src < CB->arg_size())
          E.val = CB->getArgOperand(L->src);
        if (L->firstArg >= 0)
          for (unsigned i = L->firstArg; i < CB->arg_size(); ++i)
            E.args.push_back(CB->getArgOperand(i));
        break;
      case LibKind::StrCopy:
        E.kind = WEvent::Fmt;
        E.val = nullptr;
        if ((unsigned)L->src < CB->arg_size())
          E.args.push_back(CB->getArgOperand(L->src));
        break;
      case LibKind::MemCopy:
        E.kind = WEvent::Copy;
        if ((unsigned)L->src >= CB->arg_size())
          continue;
        E.val = CB->getArgOperand(L->src);
        break;
      case LibKind::MemSet:
        E.kind = WEvent::Memset;
        E.val = L->src >= 0 && (unsigned)L->src < CB->arg_size()
                    ? CB->getArgOperand(L->src)
                    : ConstantInt::get(Type::getInt8Ty(M.getContext()), 0);
        break;
      default:
        continue;
      }
      addWrite(E, CB->getArgOperand(L->dst));
      continue;
    }
    // Declared elsewhere, or called through a pointer: fixed pointer
    // arguments may be written. Variadic arguments are taken as read-only.
    unsigned fixed = CB->getFunctionType()->getNumParams();
    for (unsigned i = 0; i < CB->arg_size() && i < fixed; ++i) {
      if (!CB->getArgOperand(i)->getType()->isPointerTy())
        continue;
      if (isa<Function>(CB->getArgOperand(i)->stripPointerCasts()))
        continue;
      WEvent E;
      E.kind = WEvent::Escape;
      E.inst = CB;
      E.arg = i;
      E.fn = G ? name : "(indirect)";
      addWrite(E, CB->getArgOperand(i));
    }
  }
}

void Engine::prepare() {
  unsigned ord = 0, apiN = 0;
  for (const Function &F : M) {
    if (F.isDeclaration())
      continue;
    if (!F.hasLocalLinkage() || F.hasAddressTaken())
      open.insert(&F);
    for (const Instruction &I : instructions(F)) {
      instOrd[&I] = ++ord;
      const auto *CB = dyn_cast<CallBase>(&I);
      if (!CB || isa<IntrinsicInst>(CB))
        continue;
      const Function *G = calleeOf(CB);
      if (!G)
        continue;
      if (!G->isDeclaration())
        callSites[G].push_back(CB);
      if (apis.count(G->getName().str())) {
        apiId[CB] = modName + "#" + std::to_string(++apiN);
        apiCalls.push_back(CB);
      }
    }
  }
  for (const Function &F : M)
    if (!F.isDeclaration())
      collectLocals(F);
  for (const Function &F : M)
    if (!F.isDeclaration())
      collectWrites(F);
}

// ---------------------------------------------------------------- matching

// Offsets at which an access through A can start: [lo, hi], hi unknown when
// an index has no known element count.
namespace {
struct StartRange {
  int64_t lo = 0, hi = 0;
  bool hiKnown = true;
};
StartRange startRange(const std::vector<Step> &p, size_t from = 0) {
  StartRange r;
  for (size_t k = from; k < p.size(); ++k) {
    const Step &s = p[k];
    if (s.kind == Step::Any) {
      if (s.count == 0)
        r.hiKnown = false;
      else
        r.hi += (int64_t)(s.count - 1) * s.stride;
    } else {
      r.lo += s.delta;
      r.hi += s.delta;
    }
  }
  return r;
}
} // namespace

Rel Engine::relation(const WEvent &E, const Addr &R, int64_t rsize) const {
  const Addr &W = E.dst;
  int64_t wsize = E.size >= 0 ? E.size
                              : (W.curTy && W.curTy->isSized()
                                     ? (int64_t)DL.getTypeAllocSize(W.curTy)
                                     : -1);
  if (constPath(W) && constPath(R)) {
    int64_t wo = pathOff(W), ro = pathOff(R);
    if (wo == ro) {
      // Only a write of known size is compared with the read: the size of a
      // string producer is an upper bound, and an API out argument or an
      // escaped address writes at the address it was given.
      if (E.kind == WEvent::Fmt || E.kind == WEvent::BoundedString || E.size < 0 || rsize < 0 || E.size == rsize)
        return Rel::Exact;
      return E.size > rsize ? Rel::Enclosing : Rel::Part;
    }
    if (wo < ro)
      return (wsize < 0 || ro < wo + wsize) ? Rel::Enclosing : Rel::None;
    return (rsize < 0 || wo < ro + rsize) ? Rel::Part : Rel::None;
  }
  StartRange w = startRange(W.path), r = startRange(R.path);
  if (w.hiKnown && wsize >= 0 && w.hi + wsize <= r.lo)
    return Rel::None;
  if (r.hiKnown && rsize >= 0 && r.hi + rsize <= w.lo)
    return Rel::None;
  const auto &wp = W.path;
  const auto &rp = R.path;
  size_t i = 0;
  for (; i < wp.size() && i < rp.size(); ++i) {
    const Step &a = wp[i], &b = rp[i];
    bool ai = a.kind == Step::Index || a.kind == Step::Any;
    bool bi = b.kind == Step::Index || b.kind == Step::Any;
    if (ai && bi) {
      if (a.stride != b.stride)
        return Rel::Part; // two views of the same memory: may overlap
      if (a.kind == Step::Index && b.kind == Step::Index && a.n != b.n)
        return Rel::None;
    } else if (a.kind == b.kind) {
      if (a.n != b.n)
        return Rel::None;
    } else {
      return Rel::Part;
    }
  }
  auto hasAny = [](const std::vector<Step> &p, size_t from) {
    for (size_t k = from; k < p.size(); ++k)
      if (p[k].kind == Step::Any)
        return true;
    return false;
  };
  if (i == wp.size() && i == rp.size())
    return Rel::Exact;
  if (i == wp.size()) {
    // The read goes deeper into the written object.
    int64_t t = startRange(rp, i).lo;
    if (wsize >= 0 && t >= wsize)
      return Rel::None;
    return (!hasAny(rp, i) && t == 0) ? Rel::Exact : Rel::Enclosing;
  }
  // The write goes deeper into the object that is read.
  int64_t t = startRange(wp, i).lo;
  if (rsize >= 0 && t >= rsize)
    return Rel::None;
  return (!hasAny(wp, i) && t == 0) ? Rel::Exact : Rel::Part;
}

// True when the extent of a write is not known: the pointer is a global
// address designating an aggregate, and the compiler folds the address of a
// first member into the address of its aggregate.
bool Engine::extentAmbiguous(const WEvent &E) const {
  return E.size < 0 && E.dst.base->kind == PBase::Global && E.dst.curTy &&
         E.dst.curTy->isAggregateType();
}

// Bytes of a char array in the initializer of GV, from `off` to the first NUL.
bool Engine::stringAt(const GlobalVariable *GV, int64_t off, std::string &out) const {
  if (!GV->hasInitializer() || off < 0)
    return false;
  Type *t = GV->getValueType();
  int64_t o = off;
  int64_t room = -1;
  for (int i = 0; i < 64 && t; ++i) {
    if (auto *ST = dyn_cast<StructType>(t)) {
      if (ST->isOpaque() || ST->getNumElements() == 0)
        return false;
      const StructLayout *SL = DL.getStructLayout(ST);
      if (o >= (int64_t)SL->getSizeInBytes())
        return false;
      unsigned k = SL->getElementContainingOffset(o);
      o -= SL->getElementOffset(k);
      t = ST->getElementType(k);
    } else if (auto *AT = dyn_cast<ArrayType>(t)) {
      int64_t es = DL.getTypeAllocSize(AT->getElementType());
      if (es == 0)
        return false;
      int64_t k = o / es;
      if (k >= (int64_t)AT->getNumElements())
        return false;
      if (AT->getElementType()->isIntegerTy(8)) {
        room = AT->getNumElements() - k;
        break;
      }
      o -= k * es;
      t = AT->getElementType();
    } else {
      return false;
    }
  }
  if (room < 0)
    return false;
  Constant *Init = const_cast<Constant *>(GV->getInitializer());
  Type *i8 = Type::getInt8Ty(GV->getContext());
  out.clear();
  if (Init->isNullValue())
    return true;
  for (int64_t i = 0; i < room; ++i) {
    auto *C = dyn_cast_or_null<ConstantInt>(
        ConstantFoldLoadFromConst(Init, i8, APInt(64, off + i, true), DL));
    if (!C)
      return false;
    unsigned char c = C->getZExtValue();
    if (c == 0)
      break;
    out.push_back((char)c);
  }
  return true;
}

} // namespace resdep
