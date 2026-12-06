// Module-wide facts gathered before evaluation: call sites, names of local
// variables, API call ids and the index of memory writes.
#include "engine.h"

#include "llvm/Analysis/ConstantFolding.h"
#include "llvm/Analysis/CaptureTracking.h"
#include "llvm/Analysis/ValueTracking.h"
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
  // every write of the index, for the writes the analysis does not place (collectUnplacedWrites)
  writeDsts_.push_back({E.inst, ptr, E.kind == WEvent::ApiOut || E.kind == WEvent::Escape});
  PVs dsts = evalPtr(ptr, nullptr, B.maxDepth);
  // A call to a function of another module that writes through the start of a
  // global variable whose extent is not known (the address of the variable or
  // of its first member): with the member-extent assumption it reaches only the
  // member the address designates (design.md 5).
  const auto *CB = (E.kind == WEvent::ApiOut || E.kind == WEvent::Escape) ? dyn_cast<CallBase>(E.inst) : nullptr;
  const Function *G = CB ? calleeOf(CB) : nullptr;
  bool other = G && G->isDeclaration();
  for (PV &p : dsts) {
    if (!p.isAddr || p.a.base->kind == PBase::Opaque)
      continue;
    WEvent e = E;
    e.dst = p.a;
    if (other && extentAmbiguous(e) && canonPath(p.a.path).empty() && !p.a.base->gv->isConstant()) {
      Addr X;
      int64_t xsize = 0;
      const Kept &kept = keptMembers(p.a.base->gv);
      if (kept.whole) {
        // writes through an address of the variable read back from memory are not
        // indexed under the variable and cannot be placed: the writer of unknown extent stays
        MemberUse &u = memberUses[{CB, E.arg, "writes", addrKey(p.a)}];
        u = MemberUse();
        u.call = CB;
        u.arg = E.arg;
        u.use = "writes";
        u.address = p.a;
        u.akey = addrKey(p.a);
        u.why = "addresses into the variable are kept in memory";
      } else if (memberOf(p.a, CB, E.arg, "writes", X, xsize)) {
        e.size = xsize;
        // the members whose addresses are kept in memory keep the writer of unknown
        // extent (writes through those addresses are not indexed under the variable)
        auto *ST = dyn_cast<StructType>(p.a.base->gv->getValueType());
        std::vector<std::pair<int64_t, int64_t>> only;
        for (unsigned f : kept.fields) {
          if (!ST || f >= ST->getNumElements())
            continue;
          int64_t lo = DL.getStructLayout(ST)->getElementOffset(f);
          int64_t hi = lo + (int64_t)DL.getTypeAllocSize(ST->getElementType(f));
          lo = std::max(lo, xsize); // X itself is covered by the narrowed writer
          if (lo < hi)
            only.push_back({lo, hi});
        }
        size_t at = std::string::npos;
        if (!only.empty()) {
          WEvent stay = E;
          stay.dst = p.a;
          stay.only = std::move(only);
          memberUses[{CB, E.arg, "writes", addrKey(p.a)}].keptMembers = kept.fields;
          at = windex[p.a.base->key].size();
          windex[p.a.base->key].push_back(std::move(stay));
        }
        if (!kept.fields.empty())
          keptStays_.push_back({p.a.base->key, at, E, p.a, xsize, p.a.base->gv,
                                {CB, E.arg, "writes", addrKey(p.a)}, kept.fields});
      }
    }
    if (p.a.base->kind == PBase::Deref)
      windexStar[starKey(*p.a.base)].push_back(e);
    windex[p.a.base->key].push_back(std::move(e));
  }
}

// Where addresses into GV are kept in memory: stored as a value, held in the
// initializer of another global, or converted to an integer, also after passing
// through functions of the module (their parameters and returns). A write
// through such an address read back from memory is indexed under the cell it
// was read from, not under GV. The result names the top-level members of GV the
// kept addresses lie in; `whole` when one is not in a top-level member (the
// start of GV, a distance not known) or cannot be placed.
// Whether every value V can take is shown to point into an object that `holder`
// accepts (a global or a local): V is such an object, an offset or cast of such a
// value, a phi or select all of whose incoming values are, or a parameter all of
// whose arguments are. The arguments of a parameter are those of the function's
// call sites when every caller is one of them: the function is internal (local,
// or in the closed world) and its address is not taken, or it is bound (every
// call through a pointer that can reach it is bound and its address does not
// escape). A parameter of an internal function whose address is taken and that
// is not bound is accepted only when the forward walk reached it (`reached`), and
// only while distanceOptimistic_; that use is counted and the index that is used
// must not rely on it. A read from memory, a call, null and anything else may be
// a pointer from outside. A value already met counts (a cycle brings in no other
// value).
bool Engine::distanceSideInside(const Value *V, const std::function<bool(const Value *)> &holder,
                                const std::set<const Value *> &reached, std::set<const Value *> &met) {
  if (met.count(V))
    return true;
  if (met.size() >= kDistanceSideValues) {
    ++limitHit("distance_side_values");
    return false;
  }
  met.insert(V);
  if (const auto *G = dyn_cast<GEPOperator>(V))
    return distanceSideInside(G->getPointerOperand(), holder, reached, met);
  if (isa<BitCastOperator>(V) || isa<AddrSpaceCastOperator>(V) || isa<FreezeInst>(V))
    return distanceSideInside(cast<User>(V)->getOperand(0), holder, reached, met);
  if (const auto *SL = dyn_cast<SelectInst>(V))
    return distanceSideInside(SL->getTrueValue(), holder, reached, met) &&
           distanceSideInside(SL->getFalseValue(), holder, reached, met);
  if (const auto *PN = dyn_cast<PHINode>(V)) {
    for (const Value *In : PN->incoming_values())
      if (!distanceSideInside(In, holder, reached, met))
        return false;
    return true;
  }
  if (isa<GlobalVariable>(V) || isa<AllocaInst>(V))
    return holder(V);
  const auto *A = dyn_cast<Argument>(V);
  if (!A)
    return false;
  const Function *G = A->getParent();
  if (!G->hasLocalLinkage() && !closedInternal(G))
    return false; // other modules may call it
  bool bound = false;
  for (const auto &bt : boundTargets)
    if (std::find(bt.second.begin(), bt.second.end(), G) != bt.second.end())
      bound = true;
  if (G->hasAddressTaken() && !bound) {
    if (!distanceOptimistic_ || !reached.count(A))
      return false;
    ++distanceOptimisticUsed_;
    return true;
  }
  auto cs = callSites.find(G);
  if (cs == callSites.end())
    return true; // no caller: the parameter takes no value
  for (const CallBase *CB : cs->second) {
    if (A->getArgNo() >= CB->arg_size())
      return false;
    if (!distanceSideInside(CB->getArgOperand(A->getArgNo()), holder, reached, met))
      return false;
  }
  return true;
}

// The top-level members of the object of A (a global or a local of structure type) that
// the address A may lie in, added to `out`. A constant path: the member its byte distance
// from the object is in (its steps may say otherwise: an index outside its array), and the
// member its first step names. With `pastEnd` (a kept address, keptMembers), a distance at
// the start of a member also gives every member that ends there: an address one past the
// end of an array (`&G.Tbl[N]`, which applyGEP places by its byte distance in the next
// member) is an address of that array too, and a pointer kept with it may step back into
// it (`Saved[-1]`). A path with a variable index: the member its first step names, when
// every step stays in it (no constant index outside its array, no byte distance step, no
// variable index over a sequence of unknown length). false: not shown to be in one member
// (the start of the object, an object that is not a structure, a distance outside it).
bool Engine::topMembers(const Addr &A, std::set<unsigned> &out, bool pastEnd) const {
  const PBase &b = *A.base;
  Type *root = b.kind == PBase::Global ? b.gv->getValueType() : b.kind == PBase::Local ? b.ai->getAllocatedType() : nullptr;
  auto *ST = dyn_cast_or_null<StructType>(root);
  std::vector<Step> path = canonPath(A.path);
  if (!ST || ST->isOpaque() || ST->getNumElements() == 0 || path.empty())
    return false;
  if (constPath(A)) {
    int64_t off = pathOff(A);
    const StructLayout *SL = DL.getStructLayout(ST);
    if (off < 0 || off >= (int64_t)SL->getSizeInBytes())
      return false;
    out.insert(SL->getElementContainingOffset(off));
    if (path[0].kind == Step::Field)
      out.insert((unsigned)path[0].n);
    if (pastEnd)
      for (unsigned m = 0; m < ST->getNumElements(); ++m)
        if ((int64_t)(SL->getElementOffset(m) + DL.getTypeAllocSize(ST->getElementType(m))) == off)
          out.insert(m);
    return true;
  }
  if (path[0].kind != Step::Field || indexOutside(A))
    return false;
  for (const Step &st : path)
    if (st.kind == Step::Offset || (st.kind == Step::Any && st.count == 0))
      return false;
  out.insert((unsigned)path[0].n);
  return true;
}

const Engine::Kept &Engine::keptMembers(const GlobalVariable *GV) {
  auto memo = keptMemo_.find(GV);
  if (memo != keptMemo_.end())
    return memo->second;
  Kept k;
  std::vector<const Value *> work{GV};
  std::set<const Value *> seen;
  std::vector<const Value *> distanceFrom; // the other sides of distances taken from GV's addresses
  auto place = [&](const Value *V) {
    // a step by a byte index over GV (`(uint8 *)&GV + i`): the kept address may be in any member
    std::set<const Value *> over;
    byteStepObjects(V, over);
    if (over.count(GV)) {
      k.whole = true;
      return;
    }
    bool found = false;
    for (const PV &p : evalPtr(V, nullptr, B.maxDepth)) {
      if (!p.isAddr || p.a.base->kind != PBase::Global || p.a.base->gv != GV)
        continue;
      found = true;
      if (!topMembers(p.a, k.fields, true))
        k.whole = true;
    }
    if (!found)
      k.whole = true;
  };
  while (!work.empty() && !k.whole) {
    const Value *V = work.back();
    work.pop_back();
    if (!seen.insert(V).second)
      continue;
    if (seen.size() > kKeptValues) {
      k.whole = true; // a limit: taken as kept anywhere
      ++limitHit("kept_address_values");
      break;
    }
    for (const User *U : V->users()) {
      if (isa<GEPOperator>(U) || isa<BitCastOperator>(U) || isa<AddrSpaceCastInst>(U) || isa<PHINode>(U) ||
          isa<SelectInst>(U) || isa<FreezeInst>(U)) {
        work.push_back(U);
      } else if (const auto *SI = dyn_cast<StoreInst>(U)) {
        if (SI->getValueOperand() == V)
          place(V);
      } else if (ptrDistance(U, distanceFrom)) {
        continue; // the difference of two addresses is a distance (the other side is checked below)
      } else if (isa<Constant>(U) || isa<PtrToIntOperator>(U) || isa<InsertValueInst>(U)) {
        place(V); // in a constant aggregate (an initializer holds it), or as an integer
      } else if (const auto *RI = dyn_cast<ReturnInst>(U)) {
        auto cs = callSites.find(RI->getFunction());
        if (open.count(RI->getFunction()) && !closedCallers(RI->getFunction()))
          place(V);
        else if (cs != callSites.end())
          for (const CallBase *C : cs->second)
            work.push_back(C);
      } else if (const auto *CB = dyn_cast<CallBase>(U)) {
        const Function *G = calleeOf(CB);
        if (CB->getCalledOperand() == V)
          continue;
        if (!G) {
          // through a pointer: into every function of the module whose address is
          // taken and that takes the argument (a function of another module that
          // the call may reach has its own reach, like a direct call to it)
          for (const Function &T : M) {
            if (T.isDeclaration() || !T.hasAddressTaken())
              continue;
            for (unsigned i = 0; i < CB->arg_size(); ++i)
              if (CB->getArgOperand(i) == V) {
                if (i < T.arg_size())
                  work.push_back(T.getArg(i));
                else if (T.isVarArg())
                  place(V);
              }
          }
          continue;
        }
        if (G->isDeclaration())
          continue; // another module's function: its own reach (design.md 5)
        for (unsigned i = 0; i < CB->arg_size(); ++i)
          if (CB->getArgOperand(i) == V) {
            // (a definition the linker may replace, or one another module defines too, is not followed:
            // what it does is not shown)
            if (i < G->arg_size() && !replaceableDefinition(*G) && !definedElsewhereToo(*G))
              work.push_back(G->getArg(i));
            else
              place(V);
          }
      }
      if (k.whole)
        break;
    }
  }
  // a distance from a pointer that is not derived from GV: GV's address can be
  // rebuilt from that pointer anywhere, so the kept addresses cannot be placed
  // (every value the other side can take must be shown to point into GV: a phi or
  // select that may also be another pointer is not; distanceSideInside)
  for (const Value *O : distanceFrom) {
    if (k.whole)
      break;
    std::set<const Value *> met;
    if (!distanceSideInside(O, [&](const Value *X) { return X == GV; }, seen, met))
      k.whole = k.distance = true;
  }
  return keptMemo_[GV] = std::move(k);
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
    // A call through a pointer whose targets are all bound writes through
    // their own stores, like a direct call.
    if (!G && boundAll.count(CB))
      continue;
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

// Call sites, the open set and the write index, with the indirect calls of
// `bound` taken as calls of their bound targets.
void Engine::buildIndex(const Bindings &bound) {
  indexComplete_ = false;
  callSites.clear();
  open.clear();
  windex.clear();
  windexStar.clear();
  writeDsts_.clear();
  boundTargets = bound.targets;
  boundAll = bound.complete;
  pins = bound.pins;
  memberUses.clear(); // recorded again by this index and the judgments made on it
  keptMemo_.clear();
  keptStays_.clear();
  distanceOptimisticUsed_ = 0;
  std::set<const Function *> boundFns;
  for (const Function &F : M) {
    if (F.isDeclaration())
      continue;
    for (const Instruction &I : instructions(F)) {
      const auto *CB = dyn_cast<CallBase>(&I);
      if (!CB || isa<IntrinsicInst>(CB))
        continue;
      const Function *G = calleeOf(CB);
      if (G && !G->isDeclaration())
        callSites[G].push_back(CB);
      auto b = bound.targets.find(CB);
      if (!G && b != bound.targets.end())
        for (const Function *T : b->second) {
          callSites[T].push_back(CB);
          boundFns.insert(T);
        }
    }
  }
  // A function whose address is taken stays open unless every call through a
  // pointer that can reach it is bound (decideIndirect checks that before it
  // binds); a function other modules can call stays open.
  // A bound function that no other module defines or references (the build's
  // closed world) has no callers but the module's.
  for (const Function &F : M)
    if (!F.isDeclaration() &&
        ((!F.hasLocalLinkage() && !(boundFns.count(&F) && closedInternal(&F))) ||
         (F.hasAddressTaken() && !boundFns.count(&F))))
      open.insert(&F);
  for (const Function &F : M)
    if (!F.isDeclaration())
      collectWrites(F);
  indexComplete_ = true;
  finishKeptStays();
}

// The member-extent assumption with addresses into the variable kept in memory (KeptStay, design.md 5): the
// writer of unknown extent stays on the kept members, because a write through a kept address read back is not
// indexed under the variable. A pointer read back and moved by a byte distance may be anywhere in the
// variable (C11 6.3.2.3p7, container_of; design.md 3.12): when the index has such a write
// (unplaced.movedByBytes, collectUnplacedWrites), the writer stays on the whole variable past the member. The
// values computed on the index before the change are forgotten.
void Engine::finishKeptStays() {
  if (keptStays_.empty())
    return;
  UnplacedWrites keep = std::move(unplaced);
  collectUnplacedWrites();
  bool moved = !unplaced.movedByBytes.empty();
  unplaced = std::move(keep);
  if (!moved)
    return;
  for (const KeptStay &k : keptStays_) {
    int64_t size = (int64_t)DL.getTypeAllocSize(k.gv->getValueType());
    if (k.xsize >= size)
      continue;
    std::vector<std::pair<int64_t, int64_t>> only{{k.xsize, size}};
    std::vector<WEvent> &at = windex[k.key];
    if (k.at != std::string::npos) {
      at[k.at].only = std::move(only);
    } else {
      WEvent stay = k.e;
      stay.dst = k.a;
      stay.only = std::move(only);
      at.push_back(std::move(stay));
    }
    MemberUse &u = memberUses[k.use];
    u.keptMembers = k.fields;
    u.keptRestMovedByBytes = true;
  }
  resetEvaluation();
}

// The bindings are decided again from no binding (distanceOptimistic_): keep the
// refusals of the member-extent assumption made on the index that is set aside and
// the functions whose address escaped on it, so that the facts show them
// (params.member_extent.discarded_pass, design.md 3.12).
void Engine::keepDiscarded() {
  discardedTypeRule = typeRuleSites_;
  discardedTypeRuleCopies = typeRuleCopies_;
  discardedUses.clear();
  for (const auto &kv : memberUses)
    if (!kv.second.applied)
      discardedUses.push_back(kv.second);
  discardedEscaped = lastEscaped_;
}

// Forget every value computed so far (the call sites changed).
void Engine::resetEvaluation() {
  memoPV_.clear();
  memoAV_.clear();
  memoLoad_.clear();
  keepFrames_.clear();
}

void Engine::prepare() {
  unsigned ord = 0, apiN = 0;
  for (const Function &F : M) {
    if (F.isDeclaration())
      continue;
    for (const Instruction &I : instructions(F)) {
      instOrd[&I] = ++ord;
      const auto *CB = dyn_cast<CallBase>(&I);
      if (!CB || isa<IntrinsicInst>(CB))
        continue;
      const Function *G = calleeOf(CB);
      if (!G) {
        if (!CB->isInlineAsm())
          ++ind.sites;
        continue;
      }
      if (apis.count(G->getName().str())) {
        apiId[CB] = modName + "#" + std::to_string(++apiN);
        apiCalls.push_back(CB);
      }
    }
  }
  for (const Function &F : M)
    if (!F.isDeclaration())
      collectLocals(F);
  // Pass 1: direct calls only. Then the targets of the indirect calls are
  // read from this index, the resolved ones are bound and the index is built
  // again, until the bindings read from the index are the bindings it was
  // built with (a bound callee can write the pointer that selects it).
  Bindings bound;
  buildIndex(bound);
  ind.passes = 1;
  if (ind.sites == 0) {
    if (distanceOptimisticUsed_) {
      // (no call through a pointer: nothing can be bound) the index must not rely
      // on parameters of functions not bound taken as pointers into the object
      keepDiscarded();
      distanceOptimistic_ = false;
      distanceRerun = 1;
      resetEvaluation();
      buildIndex(bound);
      ++ind.passes;
    }
    // the writes the analysis does not place, recorded for this module too (params.indirect_calls.unplaced_writes;
    // the member-extent assumption uses them: finishKeptStays)
    collectUnplacedWrites();
    return;
  }
  // Decides the bindings until they are the bindings the index was built with.
  // The index that is used must not take a parameter of a function that is not
  // bound as a pointer into the object (distanceSideInside): when it does, the
  // bindings are decided again from no binding without that.
  for (;;) {
    bool settled = false;
    for (int pass = 0; pass < kIndexPasses && !settled; ++pass) {
      Bindings next = decideIndirect(false);
      settled = next == bound;
      if (settled)
        break;
      bound = std::move(next);
      resetEvaluation();
      buildIndex(bound);
      ++ind.passes;
    }
    if (!settled)
      ++limitHit("index_passes");
    if (!settled && !(decideIndirect(false) == bound)) {
      // not settled: no binding is kept
      ind.notStable = 1;
      bound = Bindings();
      resetEvaluation();
      buildIndex(bound);
      ++ind.passes;
      if (distanceOptimisticUsed_ && distanceOptimistic_) {
        keepDiscarded();
        distanceOptimistic_ = false;
        distanceRerun = 1;
        resetEvaluation();
        buildIndex(bound);
        ++ind.passes;
      }
      break;
    }
    if (!distanceOptimisticUsed_ || !distanceOptimistic_)
      break;
    keepDiscarded();
    distanceOptimistic_ = false;
    distanceRerun = 1;
    bound = Bindings();
    resetEvaluation();
    buildIndex(bound);
    ++ind.passes;
  }
  decideIndirect(true); // the counts of the index that is used
  if (ind.notStable) {
    // no binding is kept: the counts must say so (the decision on the last index
    // would bind some calls that the facts show unbound)
    ind.unresolved += ind.bound;
    ind.bound = 0;
    ind.setAside = 0;
    ind.receiverSites = ind.pinned = ind.pinNotNeeded = ind.pinRefused = 0;
    ind.pinRefusedBy.clear();
    pinRefusals.clear();
  }
  resetEvaluation();
}

// ---------------------------------------------------------------- indirect calls

struct Engine::TargetScan {
  std::set<const Function *> fns;
  std::set<std::pair<const Value *, int64_t>> objs; // objects (and top-level fields) the target is read from
  bool notAFunction = false;
  unsigned outside = 0; // alternatives through a parameter of a function other modules may call
  unsigned extent = 0;  // writers of unknown extent
  unsigned self = 0;    // the call passes the object that holds the pointer to its own target
  unsigned closed = 0;  // alternatives through a parameter of a function no other module references
  unsigned readOutside = 0; // reads of the target at a constant index outside its array
};

// The functions an indirect call can reach, from the value of its callee pointer.
void Engine::scanTarget(const AV &a, const CallBase *site, TargetScan &ts, int depth) {
  if (depth > kTargetDepth || !a.cut.empty()) {
    if (depth > kTargetDepth)
      ++limitHit("callee_value_depth");
    ts.notAFunction = true;
    return;
  }
  // A parameter of an external function that no other module of the build
  // defines or references stands for no caller: the alternative is empty.
  auto closedParam = [&](const AV &p) {
    if (p.k != AV::Param || !p.cut.empty())
      return false;
    const Function *F = M.getFunction(p.s);
    return F && !F->hasLocalLinkage() && closedCallers(F);
  };
  auto outsideParam = [&](const AV &p) {
    if (p.k != AV::Param || !p.cut.empty())
      return false;
    const Function *F = M.getFunction(p.s);
    auto cs = F ? callSites.find(F) : callSites.end();
    return F && cs != callSites.end() && !cs->second.empty() && open.count(F) && !F->hasLocalLinkage();
  };
  switch (a.k) {
  case AV::Fn:
    if (const Function *F = M.getFunction(a.s))
      ts.fns.insert(F);
    else
      ts.notAFunction = true;
    return;
  case AV::Int:
    if (a.v != 0)
      ts.notAFunction = true;
    return;
  case AV::Phi:
    for (const AVp &k : a.kids)
      scanTarget(*k, site, ts, depth + 1);
    return;
  case AV::Param:
    if (closedParam(a)) {
      ++ts.closed;
      return;
    }
    if (outsideParam(a))
      ++ts.outside;
    else
      ts.notAFunction = true;
    return;
  case AV::Load: {
    if (a.baseAV && closedParam(*a.baseAV)) {
      ++ts.closed;
      return;
    }
    if (a.baseAV && outsideParam(*a.baseAV)) {
      // the object comes from a caller in another module
      ++ts.outside;
      return;
    }
    // A global that is only declared here is written by other modules.
    const PBase *b = a.addr ? a.addr->base.get() : nullptr;
    if (b && (b->kind == PBase::Global || b->kind == PBase::Local)) {
      const Value *O = b->kind == PBase::Global ? (const Value *)b->gv : (const Value *)b->ai;
      std::set<unsigned> tops;
      if (!topMembers(*a.addr, tops))
        ts.objs.insert({O, -1});
      for (unsigned m : tops)
        ts.objs.insert({O, (int64_t)m});
    }
    // A read at a constant index outside its array is not matched with the writers of the
    // cells its bytes are in (relation compares a path with a variable index step by step):
    // its writers are not all known.
    if (a.addr && indexOutside(*a.addr))
      ++ts.readOutside;
    if (b && b->kind == PBase::Global && b->gv->isDeclaration()) {
      ts.notAFunction = true;
      return;
    }
    if (a.from.empty() && !(b && b->kind == PBase::Global)) {
      ts.notAFunction = true;
      return;
    }
    for (const Src &s : a.from) {
      if (s.scope && std::string(s.scope) == "part") {
        ts.notAFunction = true;
        continue;
      }
      bool unknownExtent = s.scope && std::string(s.scope) == "maybe_enclosing";
      switch (s.kind) {
      case Src::Init:
      case Src::Store:
      case Src::CopyFrom:
        if (s.value)
          scanTarget(*s.value, site, ts, depth + 1);
        else
          ts.notAFunction = true;
        break;
      case Src::PassedTo:
        if (s.inst == site)
          ++ts.self;
        else if (unknownExtent)
          ++ts.extent;
        else
          ts.notAFunction = true;
        break;
      case Src::ApiOut:
        if (unknownExtent)
          ++ts.extent;
        else
          ts.notAFunction = true;
        break;
      default:
        ts.notAFunction = true;
        break;
      }
    }
    return;
  }
  default:
    ts.notAFunction = true;
    return;
  }
}

// Whether a value read by a load may be the address of F: its value names F,
// or is not known (a cut, an unknown value). A load whose value is an
// aggregate may hold it.
static bool mentionsFn(const AV &a, const Function *F, int depth) {
  if (depth > Engine::kFnMentionDepth) {
    ++limitHit("function_mention_depth");
    return true;
  }
  if (!a.cut.empty())
    return true;
  switch (a.k) {
  case AV::Fn:
    return a.s == F->getName();
  case AV::Unknown:
    return true;
  case AV::Load:
    for (const Src &s : a.from)
      if (s.value && mentionsFn(*s.value, F, depth + 1))
        return true;
    return a.baseAV && mentionsFn(*a.baseAV, F, depth + 1);
  default:
    for (const AVp &k : a.kids)
      if (k && mentionsFn(*k, F, depth + 1))
        return true;
    return false;
  }
}

// A load of another type (an integer, a byte, a floating value, a vector) is judged
// by where it reads instead (addressEscapes: the cells that hold the address).
bool Engine::mayLoadFunction(const LoadInst *LI, const Function *F) {
  if (LI->getType()->isAggregateType())
    return true;
  if (!LI->getType()->isPointerTy())
    return false;
  return mentionsFn(*eval(LI, nullptr, B.maxDepth), F, 0);
}

// Limits of the escape judgment (recorded in params.limits, design.md 8). A
// judgment that meets one takes the address as escaping, or the object as
// holding it anywhere.
static constexpr int kFnOffsetsDepth = Engine::kFnOffsetsDepth;
static constexpr size_t kFnOffsetsCount = Engine::kFnOffsetsCount;
static constexpr int kDeferredValues = Engine::kDeferredValues;

// Whether a constant contains the address of F anywhere (true when not known).
static bool constHolds(const Constant *C, const Function *F, int depth) {
  if (C->stripPointerCasts() == F)
    return true;
  if (depth > kFnOffsetsDepth) {
    ++limitHit("constant_depth_for_function_address");
    return true;
  }
  for (const Use &U : C->operands())
    if (const auto *K = dyn_cast<Constant>(U.get()); K && !isa<GlobalValue>(K) && constHolds(K, F, depth + 1))
      return true;
  return false;
}

// The offsets at which a constant holds the address of F. false: the offsets are
// not all known (a limit, or an expression that contains the address deeper).
static bool fnOffsets(const DataLayout &DL, const Constant *C, const Function *F, int64_t base,
                      std::vector<int64_t> &out, int depth = 0) {
  if (!C)
    return true;
  if (depth > kFnOffsetsDepth) {
    ++limitHit("constant_depth_for_function_address");
    return false;
  }
  if (out.size() > kFnOffsetsCount) {
    ++limitHit("function_address_places_per_constant");
    return false;
  }
  if (C->stripPointerCasts() == F) {
    out.push_back(base);
    return true;
  }
  bool ok = true;
  if (const auto *CS = dyn_cast<ConstantStruct>(C)) {
    const StructLayout *SL = DL.getStructLayout(CS->getType());
    for (unsigned i = 0; i < CS->getNumOperands(); ++i)
      ok &= fnOffsets(DL, CS->getOperand(i), F, base + SL->getElementOffset(i), out, depth + 1);
  } else if (const auto *CA = dyn_cast<ConstantArray>(C)) {
    int64_t es = DL.getTypeAllocSize(CA->getType()->getElementType());
    for (unsigned i = 0; i < CA->getNumOperands(); ++i)
      ok &= fnOffsets(DL, CA->getOperand(i), F, base + i * es, out, depth + 1);
  } else if (const auto *CE = dyn_cast<ConstantExpr>(C)) {
    for (const Use &U : CE->operands())
      if (const auto *K = dyn_cast<Constant>(U.get()); K && K->stripPointerCasts() == F) {
        out.push_back(base); // an expression on F's address (kept whole)
        return true;
      }
    if (constHolds(CE, F, depth))
      return false; // the address lies deeper in the expression
  }
  return ok;
}

// The places in the constant C (at `base`) of addresses of global variables: the
// pointer leaves of its structures and arrays whose underlying object is a global
// variable. false: a vector of pointers, whose places are not read here.
static bool globalPtrOffsets(const DataLayout &DL, const Constant *C, int64_t base,
                             std::vector<std::pair<int64_t, const Constant *>> &out) {
  if (!C)
    return true;
  if (C->getType()->isPointerTy()) {
    if (isa<GlobalVariable>(getUnderlyingObject(C)))
      out.push_back({base, C});
    return true;
  }
  if (const auto *CS = dyn_cast<ConstantStruct>(C)) {
    const StructLayout *SL = DL.getStructLayout(CS->getType());
    for (unsigned i = 0; i < CS->getNumOperands(); ++i)
      if (!globalPtrOffsets(DL, CS->getOperand(i), base + SL->getElementOffset(i), out))
        return false;
    return true;
  }
  if (const auto *CA = dyn_cast<ConstantArray>(C)) {
    int64_t es = DL.getTypeAllocSize(CA->getType()->getElementType());
    for (unsigned i = 0; i < CA->getNumOperands(); ++i)
      if (!globalPtrOffsets(DL, CA->getOperand(i), base + i * es, out))
        return false;
    return true;
  }
  if (isa<ConstantVector>(C) && C->getType()->isPtrOrPtrVectorTy())
    return false;
  return true;
}

// Whether the address of F leaves what the calls of the module can be seen to
// do with it (design.md 3.12). The address and every value that may carry it
// (a constant that contains it, a value loaded from where it is kept, a phi
// or select of it) may only be called, compared, or kept in an object of the
// module that other modules do not see (a local, or a global of internal
// linkage). Such an object keeps it only while the object itself stays in the
// module: its address may be offset, loaded from, written to, compared, copied
// from into another such object, or passed to a function defined in the
// module (whose parameter is then followed the same way; for a call through a
// pointer, every target of a call whose targets are resolved without setting
// anything aside, all defined in the module). Anything else is an
// escape: passing it to another call, returning it, storing it (or the address
// of an object that holds it) into memory, converting it to an integer,
// copying it into memory other modules see. The
// refinements for the closed world, the member-extent assumption and pointers
// kept in memory are described in design.md 3.12.
bool Engine::pointerCell(const Value *O, int64_t off, int64_t size) {
  // a union on the way, by the debug type of the variable (its IR type shows one member of a union only,
  // and an initializer through another member gives the variable a type without a name)
  if (unionOnTheWay(O, off, size))
    return false;
  Type *T = nullptr;
  if (const auto *GV = dyn_cast<GlobalVariable>(O))
    T = GV->getValueType();
  else if (const auto *AI = dyn_cast<AllocaInst>(O))
    T = AI->getAllocatedType();
  for (int depth = 0; T; ++depth) {
    if (depth > kPointerTypeDepth) {
      ++limitHit("pointer_type_depth"); // taken as a cell that may not be a pointer
      return false;
    }
    if (!T->isSized() || off < 0 || off + size > (int64_t)DL.getTypeAllocSize(T))
      return false;
    if (off == 0 && T->isPointerTy())
      return size == (int64_t)DL.getPointerSize();
    if (auto *ST = dyn_cast<StructType>(T)) {
      if (ST->hasName() && ST->getName().starts_with("union."))
        return false; // a union: another member may read the same bytes
      const StructLayout *SL = DL.getStructLayout(ST);
      unsigned i = SL->getElementContainingOffset(off);
      off -= SL->getElementOffset(i);
      T = ST->getElementType(i);
    } else if (auto *AT = dyn_cast<ArrayType>(T)) {
      int64_t es = DL.getTypeAllocSize(AT->getElementType());
      if (es <= 0)
        return false;
      off %= es;
      T = AT->getElementType();
    } else {
      return false;
    }
  }
  return false;
}

bool Engine::addressEscapes(const Function *F) {
  std::set<const Value *> carriers, pointers;
  std::vector<const Value *> cw, pw;
  bool esc = false;
  std::string why; // the first reason met (escapeWhy, design.md 3.12)
  auto escape = [&](const char *w) {
    if (!esc)
      why = w;
    esc = true;
  };
  // Where the address may be kept inside each holding object (cells of a known
  // size); an object with `holdWhole` may keep it anywhere. Used to judge calls to
  // functions of other modules that receive a member of such an object.
  std::map<const Value *, std::vector<std::pair<Addr, int64_t>>> holds;
  std::set<const Value *> holdWhole;
  std::vector<std::pair<const CallBase *, std::pair<unsigned, const Value *>>> deferred;
  // pointers into holding objects kept in memory: the pointer and where it is kept
  // (a store's pointer operand, or a global whose initializer holds it). An address
  // of a global that a copy out of a constant puts `off` bytes into the copy's
  // destination (`copied`, `size` bytes of it) is kept there when that global turns
  // out to be a holding object (judged when the kept pointers are used, below).
  struct KeptPtr {
    const Value *first;  // the pointer
    const Value *second; // where it is kept
    bool copied = false;
    int64_t off = 0, size = 0;
  };
  std::vector<KeptPtr> kept;
  std::vector<const Value *> distanceFrom; // the other sides of distances taken from such pointers
  int64_t psize = DL.getPointerSize();
  auto objOf = [](const Addr &A) -> const Value * {
    return A.base->kind == PBase::Global ? (const Value *)A.base->gv
           : A.base->kind == PBase::Local ? (const Value *)A.base->ai
                                          : nullptr;
  };
  // cells written through Ptr: `size` bytes at Ptr, or, with offsets, pointer
  // cells at those distances from Ptr. Where Ptr is not placed (pointer arithmetic
  // the analysis does not read, a byte at a variable index of a member that is not
  // an array, for one), the objects it is derived from may keep it anywhere.
  auto keep = [&](const Value *Ptr, int64_t size, const std::vector<int64_t> *offs) {
    bool placed = true;
    for (const PV &p : evalPtr(Ptr, nullptr, B.maxDepth)) {
      if (!p.isAddr) {
        placed &= p.other && p.other->k == AV::Int && p.other->v == 0; // a null alternative writes nothing
        continue;
      }
      const Value *O = objOf(p.a);
      if (!O) {
        placed = false;
        continue;
      }
      // a cell at a constant index outside its array: its bytes are not where its path says
      if ((size < 0 && !offs) || indexOutside(p.a)) {
        holdWhole.insert(O);
        continue;
      }
      if (!offs) {
        holds[O].push_back({p.a, size});
        continue;
      }
      for (int64_t d : *offs) {
        Addr A = p.a;
        if (!addOffset(A, d) || indexOutside(A)) {
          holdWhole.insert(O);
          break;
        }
        holds[O].push_back({A, psize});
      }
    }
    if (!placed) {
      SmallVector<const Value *, 4> objs;
      getUnderlyingObjects(Ptr, objs);
      for (const Value *O : objs)
        if (isa<AllocaInst>(O) || isa<GlobalVariable>(O))
          holdWhole.insert(O);
    }
  };
  auto carrier = [&](const Value *V) {
    if (carriers.insert(V).second)
      cw.push_back(V);
  };
  auto pointer = [&](const Value *V) {
    if (pointers.insert(V).second)
      pw.push_back(V);
  };
  // the objects a pointer may point into (through phis and selects)
  auto holder = [&](const Value *Ptr) {
    SmallVector<const Value *, 4> objs;
    getUnderlyingObjects(Ptr, objs);
    for (const Value *O : objs) {
      const auto *GV = dyn_cast<GlobalVariable>(O);
      if (!(isa<AllocaInst>(O) || (GV && closedInternal(GV))))
        escape("a pointer into a holding object may point into memory other modules see");
      else
        pointer(O);
    }
  };
  carrier(F);
  // Loads through pointers into holding objects that may read back a pointer into
  // a holding object (one kept in memory above): such a load is a pointer into a
  // holding object too. Checked again when the worklists are empty, since a
  // holding object can be found after the load is met.
  std::vector<const LoadInst *> loads;
  std::set<const LoadInst *> loadsTaken;
  // Loads of a value that is not a pointer through those pointers: one that may read
  // the bytes of a kept pointer (below) carries it as an integer; one that may read
  // the bytes of a cell that holds the address carries the address (`fnTaken`).
  std::vector<const LoadInst *> intLoads;
  std::set<const LoadInst *> intTaken, fnTaken;
  // an address of a global copied out of a constant is kept only when it points into
  // a holding object (or is not placed)
  auto keptInto = [&](const KeptPtr &kp) {
    if (!kp.copied)
      return true;
    for (const PV &q : evalPtr(kp.first, nullptr, B.maxDepth))
      if (!q.isAddr || !objOf(q.a) || pointers.count(objOf(q.a)))
        return true;
    return false;
  };
  // The module's calls through a pointer (they may reach a function whose address is
  // taken and that takes as many arguments).
  std::vector<const CallBase *> viaPointer;
  bool viaPointerListed = false;
  auto listViaPointer = [&]() {
    if (viaPointerListed)
      return;
    viaPointerListed = true;
    for (const Function &G : M)
      if (!G.isDeclaration())
        for (const Instruction &I : instructions(G))
          if (const auto *CB = dyn_cast<CallBase>(&I); CB && !isa<IntrinsicInst>(CB) && !calleeOf(CB) && !CB->isInlineAsm())
            viaPointer.push_back(CB);
  };
  // The places a load reads. The alternative of a parameter stands for the callers
  // its call sites do not show: other modules, which have no address in an object
  // that keeps a pointer into a holding object or the address itself (such an object
  // stays in the module, `holder`; a member of one that another module receives does
  // not overlap the cells that hold the address, and what that module does with it is
  // under the member-extent assumption, design.md 5), and, for a function whose
  // address is taken, the module's calls through a pointer with as many arguments,
  // whose arguments are taken instead (at the same distance below them). A parameter
  // alternative cut at the depth bound stands for the module's own callers beyond it:
  // not placed. Not placed otherwise (a PV that is not an address in an object).
  auto placesOf = [&](const LoadInst *LI) {
    PVs at;
    for (const PV &q : evalPtr(LI->getPointerOperand(), nullptr, B.maxDepth)) {
      const PBase *pb = q.isAddr ? q.a.base.get() : nullptr;
      if (!pb || pb->kind != PBase::Param || !pb->fn) {
        at.push_back(q);
        continue;
      }
      if (!pb->cut.empty()) {
        at.push_back(PV()); // callers beyond the depth bound: not placed
        continue;
      }
      const Function *G = pb->fn;
      if (!G->hasAddressTaken())
        continue;
      listViaPointer();
      int64_t d = 0;
      bool constant = true;
      for (const Step &st : q.a.path) {
        constant &= st.kind != Step::Any;
        d += st.delta;
      }
      for (const CallBase *CB : viaPointer) {
        if (!constant) {
          at.push_back(PV());
          break;
        }
        if (G->isVarArg() || CB->arg_size() != G->arg_size())
          continue;
        for (const PV &a : evalPtr(CB->getArgOperand(pb->idx), nullptr, B.maxDepth)) {
          const PBase *ab = a.isAddr ? a.a.base.get() : nullptr;
          if (ab && ab->kind == PBase::Param && ab->fn && !ab->fn->hasAddressTaken() && ab->cut.empty())
            continue; // stands for other modules only (as above)
          PV n = a;
          if (!a.isAddr || !objOf(a.a) || !addOffset(n.a, d))
            n = PV(); // not placed
          at.push_back(n);
        }
      }
    }
    return at;
  };
  // C's type rule (C11 6.5p7; G1, design.md 5): the bytes of a cell declared as a
  // pointer are read as an address only by a read of a pointer or of a character
  // type. A read of C (cRead: a load clang emitted, not one the passes made from a
  // copy, nor a structure passed in registers) whose every element is a scalar that is
  // neither (an integer of 16 bits or more, a floating value) at an address the
  // analysis does not place is taken not to read them. A read of a bit-field's storage
  // unit (bitFieldRead) is taken as a character read. It may still read a cell that
  // holds the address in another form: one not declared as a pointer (an integer it
  // was stored as, bytes copied into it), one in a union, or one whose place is not
  // known (holdWhole). Reads relying on the rule are recorded (typeRuleSites_); loads
  // of such a type the rule does not cover because they are copies, too (typeRuleCopies_).
  // 1: such a read; 2: a load of such a type that is not a read of C; 0: otherwise.
  auto scalarRead = [&](const LoadInst *LI) -> int {
    std::function<bool(Type *, int)> scalar = [&](Type *T, int depth) {
      if (depth > kPointerTypeDepth) {
        ++limitHit("pointer_type_depth"); // taken as a type that may hold a pointer
        return false;
      }
      if (auto *ST = dyn_cast<StructType>(T)) {
        for (Type *E : ST->elements())
          if (!scalar(E, depth + 1))
            return false;
        return true;
      }
      if (auto *AT = dyn_cast<ArrayType>(T))
        return scalar(AT->getElementType(), depth + 1);
      if (auto *VT = dyn_cast<VectorType>(T))
        return scalar(VT->getElementType(), depth + 1);
      return (T->isIntegerTy() && T->getIntegerBitWidth() > 8) || T->isFloatingPointTy();
    };
    if (!scalar(LI->getType(), 0))
      return 0;
    // a read of a bit-field's storage unit (found from debug info): taken as a character read,
    // whatever the unit's width (the field may be of a character type)
    if (bitFieldRead(LI))
      return 0;
    return cRead(LI) ? 1 : 2;
  };
  auto siteText = [](const Instruction *I) {
    std::string s = I->getFunction()->getName().str();
    if (const DebugLoc &L = I->getDebugLoc())
      s = cleanFile(L->getFilename()) + ":" + std::to_string(L.getLine());
    return s;
  };
  auto rootOf = [](const Value *O) -> Type * {
    if (const auto *GV = dyn_cast<GlobalVariable>(O))
      return GV->getValueType();
    if (const auto *AI = dyn_cast<AllocaInst>(O))
      return AI->getAllocatedType();
    return nullptr;
  };
  // the byte offset of the path of A (a variable row taken as row 0: the cell is at the same place in
  // every row)
  auto cellOffset = [](const Addr &A, int64_t &off) {
    off = 0;
    for (const Step &st : A.path)
      off += st.kind == Step::Any ? 0 : st.delta;
    return true;
  };
  // whether every cell that holds the address of F is declared as a pointer (no union, places known)
  auto fnCellsArePointers = [&]() {
    if (!holdWhole.empty())
      return false;
    for (const auto &kv : holds)
      for (const auto &c : kv.second) {
        int64_t off;
        if (!rootOf(kv.first) || !cellOffset(c.first, off) || !pointerCell(kv.first, off, c.second))
          return false;
      }
    return true;
  };
  auto ruleUsed = [&](const LoadInst *LI) { typeRuleSites_.insert(siteText(LI)); };
  auto copyMet = [&](const LoadInst *LI) { typeRuleCopies_.insert(siteText(LI)); };
  // The objects a load may read anywhere in: a step by a byte index over an object that is
  // not an array of bytes (byteStepObjects), which the places above put in the object's
  // first array of bytes. Such a read is not placed in the object: it may read any of its
  // cells (C11 6.3.2.3p7), and, for C's type rule, it is a read at an address not placed.
  std::map<const LoadInst *, std::set<const Value *>> overMemo, pastMemo;
  auto overOf = [&](const LoadInst *LI) -> const std::set<const Value *> & {
    auto it = overMemo.find(LI);
    if (it != overMemo.end())
      return it->second;
    std::set<const Value *> &o = overMemo[LI];
    byteStepObjects(LI->getPointerOperand(), o);
    return o;
  };
  // The places of a load that reads past the member or element its address designates
  // (pastMember): the comparison of paths does not match its bytes there with the cells
  // they read, so its bytes are compared as a range of the object instead (every place a
  // variable index can give: [lowest start, highest start + size)). Its address is placed,
  // so C's type rule is not used.
  auto spanOf = [](const Addr &A, int64_t size) {
    int64_t lo = 0, hi = 0;
    bool hiKnown = true;
    for (const Step &st : A.path) {
      if (st.kind == Step::Any) {
        if (st.count == 0)
          hiKnown = false;
        else
          hi += (int64_t)(st.count - 1) * st.stride;
      } else {
        lo += st.delta;
        hi += st.delta;
      }
    }
    return std::make_pair(lo, hiKnown && size >= 0 ? hi + size : INT64_MAX);
  };
  auto spansMeet = [&](const Addr &A, int64_t asize, const Addr &C, int64_t csize) {
    auto a = spanOf(A, asize), c = spanOf(C, csize);
    return a.first < c.second && c.first < a.second;
  };
  std::map<const LoadInst *, std::vector<Addr>> pastPlaces;
  auto pastOf = [&](const LoadInst *LI) -> const std::set<const Value *> & {
    auto it = pastMemo.find(LI);
    if (it != pastMemo.end())
      return it->second;
    std::set<const Value *> &o = pastMemo[LI];
    std::vector<Addr> &at = pastPlaces[LI];
    int64_t lsize = DL.getTypeStoreSize(LI->getType());
    for (const PV &q : evalPtr(LI->getPointerOperand(), nullptr, B.maxDepth))
      if (q.isAddr && objOf(q.a) && pastMember(q.a, lsize)) {
        o.insert(objOf(q.a));
        at.push_back(q.a);
      }
    return o;
  };
  // whether a load past its member may read `size` bytes at C in object O
  auto pastReads = [&](const LoadInst *LI, const Value *O, const Addr &C, int64_t size) {
    if (!pastOf(LI).count(O))
      return false;
    int64_t lsize = DL.getTypeStoreSize(LI->getType());
    for (const Addr &A : pastPlaces[LI])
      if (objOf(A) == O && spansMeet(A, lsize, C, size))
        return true;
    return false;
  };
  // whether a load past its member may read the address of F where O holds it
  auto pastReadsFn = [&](const LoadInst *LI, const Value *O) {
    if (!pastOf(LI).count(O))
      return false;
    if (holdWhole.count(O))
      return true;
    auto h = holds.find(O);
    if (h != holds.end())
      for (const auto &c : h->second)
        if (pastReads(LI, O, c.first, c.second))
          return true;
    return false;
  };
  // whether O holds the address of F somewhere
  auto holdsFn = [&](const Value *O) {
    auto h = holds.find(O);
    return holdWhole.count(O) || (h != holds.end() && !h->second.empty());
  };
  // Whether a load that is not a pointer may read bytes of a cell that holds the
  // address of F (`holds`, `holdWhole`; a load not placed may read any, but for the
  // type rule above): its value carries the address, or some of its bytes, as a
  // pointer read from there does.
  auto fnBytesRead = [&](const LoadInst *LI) {
    int64_t lsize = DL.getTypeStoreSize(LI->getType());
    bool viaRule = false;
    int sr = scalarRead(LI);
    for (const PV &q : placesOf(LI)) {
      const Value *O = q.isAddr ? objOf(q.a) : nullptr;
      if (!O && sr == 1 && fnCellsArePointers()) {
        viaRule = true;
        continue;
      }
      if (!O && sr == 2 && fnCellsArePointers())
        copyMet(LI); // the rule would cover a read of C of this type; a copy carries the bytes
      if (!O || holdWhole.count(O))
        return true;
      auto h = holds.find(O);
      if (h == holds.end())
        continue;
      for (const auto &c : h->second) {
        WEvent w;
        w.dst = q.a;
        w.size = lsize;
        if (relation(w, c.first, c.second) != Rel::None)
          return true;
      }
    }
    // a read past its member over a cell that holds the address
    for (const Value *O : pastOf(LI))
      if (pastReadsFn(LI, O))
        return true;
    // a byte step over an object that holds the address: any of its cells (as a read not placed)
    for (const Value *O : overOf(LI)) {
      if (!holdsFn(O))
        continue;
      if (sr == 1 && fnCellsArePointers()) {
        viaRule = true;
        continue;
      }
      if (sr == 2 && fnCellsArePointers())
        copyMet(LI);
      return true;
    }
    if (viaRule)
      ruleUsed(LI);
    return false;
  };
  // The kept pointers whose bytes the load LI may read (the cells that keep them:
  // a store's cell, a global's initializer, a copy's place; a cell not placed, or a
  // load not placed, may be any).
  auto keptBytesRead = [&](const LoadInst *LI) {
    std::vector<const Value *> origins;
    PVs at = placesOf(LI);
    int64_t lsize = DL.getTypeStoreSize(LI->getType());
    int sr = scalarRead(LI);
    bool scalar = sr == 1, viaRule = false, copied = false;
    // whether the cells that keep kp are all declared as pointers (C's type rule, above)
    auto keptAsPointer = [&](const KeptPtr &kp) {
      if (const auto *KG = kp.copied ? nullptr : dyn_cast<GlobalVariable>(kp.second)) {
        std::vector<std::pair<int64_t, const Constant *>> gp;
        if (!KG->hasInitializer() || !globalPtrOffsets(DL, KG->getInitializer(), 0, gp))
          return false;
        bool any = false;
        for (const auto &g : gp)
          if (g.second == kp.first) {
            any = true;
            if (!pointerCell(KG, g.first, psize))
              return false;
          }
        return any;
      }
      for (const PV &c : evalPtr(kp.second, nullptr, B.maxDepth)) {
        Addr A = c.a;
        int64_t off;
        const Value *R = c.isAddr && objOf(c.a) && rootOf(objOf(c.a)) ? objOf(c.a) : nullptr;
        if (!R || (kp.copied && !addOffset(A, kp.off)) || !cellOffset(A, off) ||
            !pointerCell(R, off, kp.copied ? kp.size : psize))
          return false;
      }
      return true;
    };
    const std::set<const Value *> &over = overOf(LI);
    for (const KeptPtr &kp : kept) {
      if (!keptInto(kp))
        continue;
      bool hit = false;
      // a read not placed: under C's type rule a scalar read that is neither a pointer nor a character
      // does not read a pointer kept in cells declared as pointers
      bool asPointer = sr != 0 && keptAsPointer(kp);
      bool ruleSkips = scalar && asPointer;
      bool copySkipped = sr == 2 && asPointer; // a copy of a type the rule would cover
      // a byte step over an object that keeps the pointer: any of its cells (as a read not placed)
      auto overHit = [&](const Value *O) {
        if (!over.count(O))
          return false;
        if (ruleSkips) {
          viaRule = true;
          return false;
        }
        copied |= copySkipped;
        return true;
      };
      if (const auto *KG = kp.copied ? nullptr : dyn_cast<GlobalVariable>(kp.second)) {
        // in the initializer: the places of the pointer there (all of it when not found)
        std::vector<std::pair<int64_t, const Constant *>> gp, mine;
        if (KG->hasInitializer() && globalPtrOffsets(DL, KG->getInitializer(), 0, gp))
          for (const auto &g : gp)
            if (g.second == kp.first)
              mine.push_back(g);
        hit |= overHit(KG);
        // a read past its member over the pointer's place in the initializer (anywhere when not found)
        if (!hit && pastOf(LI).count(KG)) {
          if (mine.empty())
            hit = true;
          for (const auto &g : mine) {
            Addr A;
            hit |= !cellAt(globalBase(KG), g.first, A) || pastReads(LI, KG, A, psize);
          }
        }
        for (const PV &q : at) {
          if (hit)
            break;
          if (!q.isAddr || !objOf(q.a)) {
            if (ruleSkips) {
              viaRule = true;
              continue;
            }
            copied |= copySkipped;
            hit = true;
            break;
          }
          if (objOf(q.a) != KG)
            continue;
          if (mine.empty()) {
            hit = true;
            break;
          }
          for (const auto &g : mine) {
            Addr A;
            WEvent w;
            w.dst = q.a;
            w.size = lsize;
            hit |= !cellAt(globalBase(KG), g.first, A) || relation(w, A, psize) != Rel::None;
          }
        }
      } else {
        for (const PV &c : evalPtr(kp.second, nullptr, B.maxDepth)) {
          Addr A = c.a;
          int64_t size = kp.copied ? kp.size : psize;
          if (!c.isAddr || !objOf(c.a) || (kp.copied && !addOffset(A, kp.off))) {
            hit = true;
            break;
          }
          if (overHit(objOf(c.a)) || pastReads(LI, objOf(c.a), A, size)) {
            hit = true;
            break;
          }
          for (const PV &q : at) {
            if (!q.isAddr || !objOf(q.a)) {
              if (ruleSkips) {
                viaRule = true;
                continue;
              }
              copied |= copySkipped;
              hit = true;
              break;
            }
            if (objOf(q.a) != objOf(A))
              continue;
            WEvent w;
            w.dst = q.a;
            w.size = lsize;
            hit |= relation(w, A, size) != Rel::None;
          }
          if (hit)
            break;
        }
      }
      if (hit && std::find(origins.begin(), origins.end(), kp.first) == origins.end())
        origins.push_back(kp.first);
    }
    if (viaRule && origins.empty())
      ruleUsed(LI);
    if (copied)
      copyMet(LI);
    return origins;
  };
  auto mentionsHolder = [&](const AV &a, auto &self, int depth) -> bool {
    if (depth > kHolderMentionDepth) {
      ++limitHit("holder_mention_depth");
      return true;
    }
    if (!a.cut.empty())
      return true;
    switch (a.k) {
    case AV::Unknown:
      return true;
    case AV::AddrK: {
      const PBase &b = *a.addr->base;
      if (b.kind == PBase::Global)
        return pointers.count(b.gv) > 0;
      if (b.kind == PBase::Local)
        return pointers.count(b.ai) > 0;
      if (b.kind == PBase::Deref || b.kind == PBase::Opaque)
        return true;
      return false;
    }
    case AV::Load:
      for (const Src &s : a.from)
        if (s.value && self(*s.value, self, depth + 1))
          return true;
      return false;
    default:
      for (const AVp &k : a.kids)
        if (k && self(*k, self, depth + 1))
          return true;
      return false;
    }
  };
  for (bool again = true; again && !esc;) {
  again = false;
  while (!esc && (!cw.empty() || !pw.empty())) {
    if (!cw.empty()) {
      const Value *V = cw.back();
      cw.pop_back();
      for (const User *U : V->users()) {
        if (esc)
          break;
        if (const auto *CB = dyn_cast<CallBase>(U)) {
          if (CB->getCalledOperand() == V && !CB->hasArgument(V))
            continue;
          escape("the address is passed as an argument");
        } else if (const auto *SI = dyn_cast<StoreInst>(U)) {
          if (SI->getPointerOperand() == V) {
            escape("the address is stored through");
          } else {
            holder(SI->getPointerOperand());
            keep(SI->getPointerOperand(), DL.getTypeStoreSize(SI->getValueOperand()->getType()), nullptr);
          }
        } else if (isa<ICmpInst>(U)) {
          continue;
        } else if (const auto *GV = dyn_cast<GlobalVariable>(U)) {
          holder(GV); // in the initializer
          std::vector<int64_t> offs;
          bool all = !GV->hasInitializer() || fnOffsets(DL, GV->getInitializer(), F, 0, offs);
          if (offs.empty() || !all)
            holdWhole.insert(GV);
          for (int64_t o : offs) {
            Addr A;
            if (cellAt(globalBase(GV), o, A))
              holds[GV].push_back({A, psize});
            else
              holdWhole.insert(GV);
          }
        } else if (isa<ConstantAggregate>(U) || isa<ConstantExpr>(U) || isa<PHINode>(U) || isa<SelectInst>(U) ||
                   isa<BitCastInst>(U) || isa<AddrSpaceCastInst>(U) || isa<InsertValueInst>(U) ||
                   isa<ExtractValueInst>(U) || isa<FreezeInst>(U)) {
          carrier(U);
        } else {
          escape("the address is returned, converted or used otherwise");
        }
      }
      continue;
    }
    const Value *P = pw.back();
    pw.pop_back();
    for (const User *U : P->users()) {
      if (esc)
        break;
      if (isa<GEPOperator>(U) || isa<BitCastOperator>(U) || isa<PHINode>(U) || isa<SelectInst>(U) ||
          isa<AddrSpaceCastInst>(U)) {
        pointer(U);
      } else if (const auto *LI = dyn_cast<LoadInst>(U)) {
        if (mayLoadFunction(LI, F))
          carrier(LI);
        if (LI->getType()->isPointerTy())
          loads.push_back(LI); // may read back a pointer into a holding object (below)
        else
          intLoads.push_back(LI); // may read the bytes of one as an integer (below)
      } else if (const auto *SI = dyn_cast<StoreInst>(U)) {
        if (SI->getValueOperand() == P) {
          // the address of (a member of) a holding object is kept in memory: that
          // memory must stay in the module, and what is read back from it is followed
          holder(SI->getPointerOperand());
          kept.push_back({P, SI->getPointerOperand()});
        }
      } else if (isa<ICmpInst>(U)) {
        continue;
      } else if (const auto *RI = dyn_cast<ReturnInst>(U)) {
        // returned by a function only the module calls: its calls are pointers too
        const Function *R = RI->getFunction();
        if (!closedInternal(R) || R->hasAddressTaken()) {
          escape("a pointer into a holding object is returned by a function other modules may call");
        } else if (auto cs = callSites.find(R); cs != callSites.end()) {
          for (const CallBase *C : cs->second)
            pointer(C);
        }
      } else if (const auto *KG = dyn_cast<GlobalVariable>(U)) {
        // the whole initializer of a global: that global must stay in the module (as below)
        holder(KG);
        kept.push_back({P, KG});
      } else if (isa<ConstantAggregate>(U)) {
        // kept in the initializer of a global: that global must stay in the module
        // (as above); the initializers that contain it are found through constant users
        std::vector<const Value *> up{U};
        std::set<const Value *> seenUp;
        while (!up.empty() && !esc) {
          const Value *C = up.back();
          up.pop_back();
          if (!seenUp.insert(C).second)
            continue;
          for (const User *W : C->users()) {
            if (const auto *GV = dyn_cast<GlobalVariable>(W)) {
              holder(GV);
              kept.push_back({P, GV});
            } else if (isa<ConstantAggregate>(W))
              up.push_back(W);
            else
              escape("a pointer into a holding object is in a constant used otherwise");
          }
        }
      } else if (const auto *MT = dyn_cast<MemTransferInst>(U)) {
        if (MT->getRawSource() == P) {
          holder(MT->getRawDest()); // copied into another object
          // the copied cells: where a constant source holds the address, else the copied bytes
          int64_t len = -1;
          if (const auto *CI = dyn_cast<ConstantInt>(MT->getLength()))
            len = CI->getSExtValue();
          std::vector<int64_t> rel;
          std::vector<KeptPtr> relKept; // addresses of globals the constant puts into the destination
          bool known = len > 0;
          for (const PV &s : evalPtr(P, nullptr, B.maxDepth)) {
            const PBase &sb = *s.a.base;
            if (!known || !s.isAddr || sb.kind != PBase::Global || !sb.gv->isConstant() ||
                !sb.gv->hasDefinitiveInitializer()) {
              known = false;
              break;
            }
            std::vector<int64_t> offs;
            if (!fnOffsets(DL, sb.gv->getInitializer(), F, 0, offs)) {
              known = false;
              break;
            }
            std::vector<Step> sp = canonPath(s.a.path);
            int la = -1;
            for (size_t i = 0; i < sp.size(); ++i)
              if (sp[i].kind == Step::Any)
                la = la < 0 ? (int)i : -2;
            if (la == -2 || (la >= 0 && (la + 1 != (int)sp.size() || sp[la].stride < len))) {
              known = false;
              break;
            }
            int64_t pre = 0;
            for (int i = 0; i < (la < 0 ? (int)sp.size() : la); ++i)
              pre += sp[i].delta;
            for (int64_t c : offs) {
              int64_t r = c - pre;
              if (la >= 0 && r >= 0)
                r %= sp[la].stride;
              if (r >= 0 && r + psize <= len)
                rel.push_back(r);
            }
            // addresses of globals in the copied bytes (any of their bytes): a pointer
            // into a holding object among them is kept in the destination
            std::vector<std::pair<int64_t, const Constant *>> gptrs;
            if (!globalPtrOffsets(DL, sb.gv->getInitializer(), 0, gptrs)) {
              known = false;
              break;
            }
            for (const auto &[c, K] : gptrs) {
              auto add = [&](int64_t r) { // the pointer's bytes at r..r+psize of the copied bytes
                int64_t lo = std::max<int64_t>(r, 0), hi = std::min<int64_t>(r + psize, len);
                if (lo < hi)
                  relKept.push_back({K, MT->getRawDest(), true, lo, hi - lo});
              };
              int64_t r = c - pre;
              if (la < 0) {
                add(r);
                continue;
              }
              // a variable row: the rows its bytes lie in
              int64_t st = sp[la].stride;
              auto rowOf = [&](int64_t x) { return x >= 0 ? x / st : -((-x + st - 1) / st); };
              int64_t r0 = rowOf(r), r1 = rowOf(r + psize - 1);
              for (int64_t row = std::max<int64_t>(r0, 0); row <= r1; ++row)
                add(r - row * st);
            }
          }
          if (known) {
            keep(MT->getRawDest(), -1, &rel);
            kept.insert(kept.end(), relKept.begin(), relKept.end());
          } else {
            keep(MT->getRawDest(), len, nullptr);
          }
        }
      } else if (ptrDistance(U, distanceFrom)) {
        continue; // the difference of two addresses is a distance (the other side is checked below)
      } else if (isa<MemSetInst>(U) || isa<DbgInfoIntrinsic>(U) ||
                 (isa<IntrinsicInst>(U) && cast<IntrinsicInst>(U)->isLifetimeStartOrEnd())) {
        continue;
      } else if (const auto *CB = dyn_cast<CallBase>(U)) {
        // a function defined in the module, or a call through a pointer whose
        // targets are known and defined in the module: its parameter is followed
        std::vector<const Function *> callees;
        if (const Function *G = calleeOf(CB))
          callees.push_back(G);
        else if (auto kt = knownTargets_.find(CB); kt != knownTargets_.end())
          callees = kt->second;
        if (callees.empty() || CB->getCalledOperand() == P) {
          escape("a pointer into a holding object is passed to a call through a pointer whose targets are not resolved");
          break;
        }
        for (const Function *G : callees) {
          if (G->isDeclaration() && calleeOf(CB) == G) {
            // a function of another module: judged below with the member it receives
            for (unsigned i = 0; i < CB->arg_size(); ++i)
              if (CB->getArgOperand(i) == P)
                deferred.push_back({CB, {i, P}});
            continue;
          }
          if (G->isDeclaration() || G->isVarArg()) {
            escape("a pointer into a holding object is passed to a function with no definition or with variable arguments");
            break;
          }
          if (replaceableDefinition(*G)) {
            escape("a pointer into a holding object is passed to a function whose definition can be replaced at link time");
            break;
          }
          if (definedElsewhereToo(*G)) {
            escape("a pointer into a holding object is passed to a function that another module of the build defines too");
            break;
          }
          for (unsigned i = 0; i < CB->arg_size(); ++i)
            if (CB->getArgOperand(i) == P) {
              if (i < G->arg_size())
                pointer(G->getArg(i));
              else
                escape("a pointer into a holding object is passed as a variable argument");
            }
        }
      } else {
        escape("a pointer into a holding object is returned, converted to an integer or kept in an aggregate");
      }
    }
  }
  // A pointer read by a byte step over an object (overOf), or past its member (pastOf), is
  // placed in neither of the ways above: it may read the address where the object holds it,
  // or a kept pointer where the object keeps one.
  auto overKeeps = [&](const LoadInst *LI) {
    const std::set<const Value *> &over = overOf(LI), &past = pastOf(LI);
    if (over.empty() && past.empty())
      return false;
    for (const KeptPtr &kp : kept) {
      if (!keptInto(kp))
        continue;
      if (const auto *KG = kp.copied ? nullptr : dyn_cast<GlobalVariable>(kp.second)) {
        if (over.count(KG) || past.count(KG))
          return true; // (anywhere in the initializer)
        continue;
      }
      for (const PV &c : evalPtr(kp.second, nullptr, B.maxDepth)) {
        Addr A = c.a;
        if (!c.isAddr || !objOf(c.a) || over.count(objOf(c.a)) || (kp.copied && !addOffset(A, kp.off)) ||
            pastReads(LI, objOf(c.a), A, kp.copied ? kp.size : psize))
          return true;
      }
    }
    return false;
  };
  // A pointer read from an object that may hold the address anywhere (holdWhole: a cell not placed) may
  // read it: Pass 4 does not index that cell where the read is, so the read's value does not show it.
  auto readsHeldWhole = [&](const LoadInst *LI) {
    if (holdWhole.empty())
      return false;
    for (const PV &q : placesOf(LI))
      if (q.isAddr && objOf(q.a) && holdWhole.count(objOf(q.a)))
        return true;
    return false;
  };
  // A pointer read at a place the analysis does not place (through a pointer read back from memory, pointer
  // arithmetic it does not read, a parameter cut at the depth bound): Pass 4 indexes such a read under the
  // cell the pointer came from, not under the holding object it points into, so the read's value does not
  // show the address where that object holds it. Under C's type rule (G1, design.md 5) a read of a pointer
  // is still taken to read it, as a character read is (fnBytesRead): the read carries the address.
  auto readsNotPlaced = [&](const LoadInst *LI) {
    for (const PV &q : placesOf(LI))
      if (!q.isAddr || !objOf(q.a))
        return true;
    return false;
  };
  for (const LoadInst *LI : loads) {
    if (!esc && !fnTaken.count(LI) &&
        (std::any_of(overOf(LI).begin(), overOf(LI).end(), [&](const Value *O) { return holdsFn(O); }) ||
         std::any_of(pastOf(LI).begin(), pastOf(LI).end(), [&](const Value *O) { return pastReadsFn(LI, O); }) ||
         readsHeldWhole(LI) || readsNotPlaced(LI))) {
      fnTaken.insert(LI);
      carrier(LI);
      again = true;
    }
    if (!esc && !loadsTaken.count(LI) &&
        (mentionsHolder(*eval(LI, nullptr, B.maxDepth), mentionsHolder, 0) || overKeeps(LI))) {
      loadsTaken.insert(LI);
      pointer(LI);
      again = true;
    }
  }
  // The address (or some of its bytes) read as an integer, a byte, a floating value
  // or a vector from a cell that holds it is a carrier like a pointer read from there
  // (a byte-wise copy of the address, for one). Checked again when the worklists are
  // empty, since a cell can be found to hold the address after the load is met.
  for (const LoadInst *LI : intLoads)
    if (!esc && !fnTaken.count(LI) && !LI->getType()->isAggregateType() && fnBytesRead(LI)) {
      fnTaken.insert(LI);
      carrier(LI);
      again = true;
    }
  // The bytes of a kept pointer read as an integer (a byte-wise copy, for one) carry
  // that pointer: stored, they keep it where they are stored (as the pointer they
  // were read from); made a pointer again, it is a pointer into a holding object;
  // cast, combined by arithmetic, or chosen by a phi or select, still carried;
  // compared or branched on, nothing. Any other use lets the address out.
  for (size_t li = 0; li < intLoads.size() && !esc; ++li) {
    const LoadInst *LI = intLoads[li];
    if (intTaken.count(LI))
      continue;
    std::vector<const Value *> origins = keptBytesRead(LI);
    if (origins.empty())
      continue;
    intTaken.insert(LI);
    again = true;
    std::vector<const Value *> iw{LI};
    std::set<const Value *> iseen;
    while (!iw.empty() && !esc) {
      const Value *V = iw.back();
      iw.pop_back();
      if (!iseen.insert(V).second)
        continue;
      for (const User *U : V->users()) {
        if (isa<IntToPtrInst>(U)) {
          pointer(U);
        } else if (isa<CastInst>(U) || isa<BinaryOperator>(U) || isa<FreezeInst>(U) || isa<PHINode>(U) ||
                   (isa<SelectInst>(U) && cast<SelectInst>(U)->getCondition() != V)) {
          iw.push_back(U);
        } else if (isa<CmpInst>(U) || isa<SelectInst>(U) || isa<BranchInst>(U) || isa<SwitchInst>(U) ||
                   isa<DbgInfoIntrinsic>(U)) {
          continue;
        } else if (const auto *SI = dyn_cast<StoreInst>(U); SI && SI->getValueOperand() == V) {
          SmallVector<const Value *, 4> objs;
          getUnderlyingObjects(SI->getPointerOperand(), objs);
          for (const Value *O : objs)
            if (!isa<AllocaInst>(O) && !(isa<GlobalVariable>(O) && closedInternal(cast<GlobalVariable>(O))))
              escape("the bytes of a pointer into a holding object may be read as an integer and stored into "
                     "memory other modules see");
          if (esc)
            break;
          holder(SI->getPointerOperand());
          for (const Value *O : origins)
            kept.push_back({O, SI->getPointerOperand()});
        } else {
          escape("the bytes of a pointer into a holding object may be read as an integer and used otherwise");
          break;
        }
      }
    }
  }
  }
  // A distance is not an address only when its other side points into a holding
  // object too (then neither address leaves the module through it); a distance
  // from any other pointer lets that pointer's holder rebuild the address. Every
  // value the other side can take must be shown to be such an address: a phi or
  // select that may also be another pointer, or a pointer read from memory whose
  // values are not placed, is not.
  for (const Value *O : distanceFrom) {
    if (esc)
      break;
    std::set<const Value *> met;
    if (!distanceSideInside(O, [&](const Value *X) { return pointers.count(X) > 0; }, pointers, met)) {
      escape("a distance from a pointer outside the holding objects is taken");
      distanceEscapes.insert(F);
    }
  }
  // A kept pointer that is not shown to designate a member of its object that
  // cannot hold the address gives access to the address: the memory that keeps
  // it is then a holding cell itself (judged below like the cells that hold it).
  for (const auto &kp : kept) {
    bool member = true;
    for (const PV &p : evalPtr(kp.first, nullptr, B.maxDepth)) {
      const Value *O = p.isAddr ? objOf(p.a) : nullptr;
      if (!p.isAddr || !O) {
        member = p.isAddr || (p.other && p.other->k == AV::Int && p.other->v == 0);
        if (!member)
          break;
        continue;
      }
      if (!pointers.count(O))
        continue;
      Addr X;
      int64_t xsize = 0;
      if (holdWhole.count(O) || !memberOf(p.a, nullptr, 0, "kept", X, xsize)) {
        member = false;
        break;
      }
      for (const auto &h : holds[O]) {
        WEvent w;
        w.dst = h.first;
        w.size = h.second;
        member &= relation(w, X, xsize) == Rel::None;
      }
      if (!member)
        break;
    }
    if (!member) {
      if (kp.copied) {
        std::vector<int64_t> at{kp.off};
        keep(kp.second, -1, &at);
      } else if (isa<GlobalVariable>(kp.second)) {
        holdWhole.insert(kp.second);
      } else {
        keep(kp.second, psize, nullptr);
      }
    }
  }
  // Calls to functions of other modules that receive a pointer into a holding
  // object: with the member-extent assumption the callee reaches only the member
  // the pointer designates; the address escapes when that member may hold it.
  for (const auto &d : deferred) {
    if (esc)
      break;
    const CallBase *CB = d.first;
    // a pointer read from memory: the addresses written there
    // (a pointer computed from a pointer read from memory: the addresses written
    // there, marked `inside`, since the computed pointer lies in what they designate)
    PVs ps;
    std::vector<bool> inside;
    for (const PV &p : evalPtr(d.second.second, nullptr, B.maxDepth)) {
      if (!p.isAddr || p.a.base->kind != PBase::Deref) {
        ps.push_back(p);
        inside.push_back(false);
        continue;
      }
      AVp top = eval(d.second.second, nullptr, B.maxDepth);
      std::vector<std::pair<const AV *, bool>> work{{top.get(), false}};
      for (int n = 0; !work.empty(); ++n) {
        if (n >= kDeferredValues) {
          // a limit: what is left is not known
          ++limitHit("escape_pointer_values");
          ps.push_back(PV());
          inside.push_back(false);
          break;
        }
        auto [a, in] = work.back();
        work.pop_back();
        if (a->k == AV::AddrK && a->cut.empty() && a->addr->base->kind != PBase::Deref) {
          PV q;
          q.isAddr = true;
          q.a = *a->addr;
          ps.push_back(q);
          inside.push_back(in);
        } else if (a->k == AV::AddrK && a->cut.empty() && a->baseAV) {
          // an address below a pointer value: the pointer's own addresses
          bool below = in;
          for (const Step &st : a->addr->path)
            below |= st.kind == Step::Any || st.delta != 0;
          work.push_back({a->baseAV.get(), below});
        } else if (a->k == AV::Phi) {
          for (const AVp &k : a->kids)
            work.push_back({k.get(), in});
        } else if (const AV *pb = a->k == AV::Load || a->k == AV::AddrK ? a->baseAV.get() : nullptr;
                   pb && pb->k == AV::Param && pb->cut.empty() && M.getFunction(pb->s) &&
                   closedCallers(M.getFunction(pb->s))) {
          continue; // below a parameter alternative that stands for no caller
        } else if (a->k == AV::Load && a->cut.empty() && !a->from.empty()) {
          for (const Src &s : a->from)
            if (s.value) {
              work.push_back({s.value.get(), in});
            } else if (s.kind != Src::ApiOut && s.kind != Src::PassedTo) {
              ps.push_back(PV()); // a writer without a value: not known
              inside.push_back(in);
            }
          // (a pointer another module wrote points into a holding object only if
          // that object's address left the module, which is what is judged here)
        } else if (a->k == AV::Int && a->v == 0) {
          continue;
        } else if (const Function *PF = a->k == AV::Param && a->cut.empty() ? M.getFunction(a->s) : nullptr;
                   PF && closedCallers(PF)) {
          continue; // a parameter alternative of a function no other module calls stands for no caller
        } else {
          ps.push_back(PV());
          inside.push_back(in);
        }
      }
      break;
    }
    for (size_t pi = 0; pi < ps.size(); ++pi) {
      const PV &p = ps[pi];
      if (!p.isAddr) {
        if (p.other && p.other->k == AV::Int && p.other->v == 0)
          continue;
        escape("a pointer passed to another module is not placed");
        break;
      }
      const PBase &pb = *p.a.base;
      if (pb.kind == PBase::Param && pb.fn && pb.cut.empty() && !pb.fn->hasLocalLinkage() && closedCallers(pb.fn))
        continue; // no other module of the build calls that function (a cut alternative stands for its callers)
      const Value *O = objOf(p.a);
      if (!O) {
        escape("a pointer passed to another module is not placed");
        break;
      }
      if (!pointers.count(O))
        continue; // not an object that holds the address
      Addr X;
      int64_t xsize = 0;
      // a pointer into a holding object kept inside X: a callee that may read X's
      // pointers is not under the assumption for them (design.md 5)
      std::function<bool(const Addr &, int64_t)> keptIn = [&](const Addr &M, int64_t msize) {
        for (const auto &kp : kept) {
          if (!keptInto(kp))
            continue; // an address of a global copied out of a constant, not into a holding object
          const auto *KG = kp.copied ? nullptr : dyn_cast<GlobalVariable>(kp.second);
          for (const PV &q : KG ? PVs() : evalPtr(kp.second, nullptr, B.maxDepth)) {
            if (!q.isAddr || !objOf(q.a))
              return true; // kept where it is not known
            if (objOf(q.a) != objOf(M))
              continue;
            WEvent w;
            w.dst = q.a;
            w.size = psize;
            if (kp.copied) {
              w.size = kp.size;
              if (!addOffset(w.dst, kp.off))
                return true; // kept where it is not known
            }
            if (relation(w, M, msize) != Rel::None)
              return true;
          }
          if (KG && (const Value *)KG == objOf(M))
            return true; // in the initializer of X's object
        }
        return false;
      };
      if (holdWhole.count(O) || !memberOf(p.a, CB, d.second.first, "escape", X, xsize, inside[pi], &keptIn)) {
        escape(holdWhole.count(O) ? "a holding object that may hold the address anywhere is passed to another module"
                                  : "a pointer into a holding object is passed to another module without the member extent");
        break;
      }
      for (const auto &h : holds[O]) {
        WEvent w;
        w.dst = h.first;
        w.size = h.second;
        if (relation(w, X, xsize) != Rel::None) {
          escape("the member passed to another module may hold the address");
          break;
        }
      }
      if (esc)
        break;
    }
  }
  lastEscapeWhy_ = esc ? why : std::string();
  return esc;
}

// The objects of the module a pointer may point into (collectUnplacedWrites), followed
// back through offsets, casts, phis and selects; from a parameter to the arguments of
// the module's calls of its function (and of every call through a pointer with as many
// arguments, when its address is taken); from a call of a function of the module to
// the pointers it returns. A pointer read from memory, made from an integer, returned
// by a function with no code in the module or by a call through a pointer, and a
// parameter of a function other modules may call (their pointers) may point into an
// object whose address is kept in memory, converted to an integer or given to another
// module: `anywhere`. Nothing is cut: each value is met once, so a chain of calls of
// any length is followed (a parameter cut at the depth bound stands for the module's
// own callers, which are followed here).
const std::vector<const CallBase *> &Engine::callsThroughPointers() {
  if (!viaPointerListed_) {
    viaPointerListed_ = true;
    for (const Function &G : M)
      if (!G.isDeclaration())
        for (const Instruction &I : instructions(G))
          if (const auto *CB = dyn_cast<CallBase>(&I); CB && !isa<IntrinsicInst>(CB) && !calleeOf(CB) && !CB->isInlineAsm())
            viaPointerCalls_.push_back(CB);
  }
  return viaPointerCalls_;
}

void Engine::pointerObjects(const Value *P, std::set<const Value *> &objs, bool &anywhere) {
  std::vector<const Value *> work{P};
  std::set<const Value *> seen;
  while (!work.empty()) {
    const Value *V = work.back();
    work.pop_back();
    if (!seen.insert(V).second)
      continue;
    if (isa<GlobalVariable>(V) || isa<AllocaInst>(V)) {
      objs.insert(V);
    } else if (isa<ConstantPointerNull>(V) || isa<UndefValue>(V) || isa<Function>(V)) {
      continue;
    } else if (const auto *GA = dyn_cast<GlobalAlias>(V)) {
      work.push_back(GA->getAliasee());
    } else if (const auto *G = dyn_cast<GEPOperator>(V)) {
      work.push_back(G->getPointerOperand());
    } else if (isa<BitCastOperator>(V) || isa<AddrSpaceCastOperator>(V) || isa<FreezeInst>(V)) {
      work.push_back(cast<User>(V)->getOperand(0));
    } else if (const auto *PN = dyn_cast<PHINode>(V)) {
      for (const Value *In : PN->incoming_values())
        work.push_back(In);
    } else if (const auto *SL = dyn_cast<SelectInst>(V)) {
      work.push_back(SL->getTrueValue());
      work.push_back(SL->getFalseValue());
    } else if (const auto *A = dyn_cast<Argument>(V)) {
      const Function *F = A->getParent();
      unsigned i = A->getArgNo();
      for (const Use &U : F->uses())
        if (const auto *CB = dyn_cast<CallBase>(U.getUser()); CB && CB->isCallee(&U) && i < CB->arg_size())
          work.push_back(CB->getArgOperand(i));
      if (F->hasAddressTaken())
        for (const CallBase *CB : callsThroughPointers())
          if (i < CB->arg_size() && (CB->arg_size() == F->arg_size() || F->isVarArg()))
            work.push_back(CB->getArgOperand(i));
      if (open.count(F))
        anywhere = true; // other modules' callers
    } else if (const auto *CB = dyn_cast<CallBase>(V)) {
      const Function *G = calleeOf(CB);
      if (G && !G->isDeclaration()) {
        for (const BasicBlock &BB : *G)
          if (const auto *RI = dyn_cast<ReturnInst>(BB.getTerminator()); RI && RI->getReturnValue())
            work.push_back(RI->getReturnValue());
      } else {
        anywhere = true;
      }
    } else {
      anywhere = true; // read from memory, made from an integer, ...
    }
  }
}

// Whether the pointer P is a pointer whose object is not known moved by a byte distance
// (collectUnplacedWrites): on P's way back (offsets, casts, phis, selects, a parameter to the
// arguments of the module's calls of its function and of every call through a pointer with as
// many arguments when its address is taken, a call of a function of the module to the pointers
// it returns, and through the integer of a pointer made from an integer) there is a step by a
// byte distance, constant or not (a step of one byte, `(char *)p - k`, or integer arithmetic on
// the integer of a pointer, `(T *)((uintptr)p - k)`: the container_of form), and before it a
// pointer whose object is not known (read back from memory, made from an integer read back from
// memory, returned by a function with no code in the module or by a call through a pointer, a
// parameter of a function other modules may call). A character pointer may walk every byte of
// the object it points into (C11 6.3.2.3p7), and that object may be the whole variable that
// holds the member the pointer was taken from, so the moved pointer may be anywhere in it.
// A step of zero bytes and a pointer converted to an integer and back unchanged do not move it.
// From an integer (`fromInteger`: a value stored in memory, movedStores) the walk goes back through the
// integer's computation; an integer that is not the integer of a pointer met on the way (read from memory,
// a parameter, a call's result) counts as one whose object is not known only when it is as wide as a pointer
// and the module stores the integer of a pointer somewhere (pointerIntegersStored): only then can memory hold
// one. An integer narrower than a pointer carries no address (design.md 5, the same reading as elsewhere).
bool Engine::byteMoved(const Value *P, bool fromInteger) {
  const unsigned ptrBits = DL.getPointerSizeInBits();
  auto wide = [&](const Value *V) { return V->getType()->isIntegerTy() && V->getType()->getIntegerBitWidth() >= ptrBits; };
  if (fromInteger && !wide(P))
    return false;
  auto byteStep = [&](const GEPOperator *G) {
    Type *st = G->getSourceElementType();
    if (G->getNumIndices() != 1 || !st->isSized() || DL.getTypeAllocSize(st) != 1)
      return false;
    const auto *C = dyn_cast<ConstantInt>(G->idx_begin()->get());
    return !C || !C->isZero();
  };
  // (value, moved by a distance on the way, through the integer of a pointer on the way, a pointer met on the
  // way: always from a pointer; from an integer, once the walk passes the conversion of a pointer to it)
  std::vector<std::tuple<const Value *, bool, bool, bool>> work{{P, false, fromInteger, !fromInteger}};
  std::set<std::tuple<const Value *, bool, bool, bool>> seen;
  while (!work.empty()) {
    auto [V, stepped, viaInt, sawPtr] = work.back();
    work.pop_back();
    if (!seen.insert({V, stepped, viaInt, sawPtr}).second)
      continue;
    auto from = [&, stepped = stepped, viaInt = viaInt, sawPtr = sawPtr](const Value *X, bool s, bool i = false,
                                                                          bool p = false) {
      work.push_back({X, stepped || s, viaInt || i, sawPtr || p});
    };
    // an integer whose object is not known: the integer of a pointer (met on the way), or any integer when
    // the module stores the integer of a pointer
    bool unknownCounts = sawPtr || !V->getType()->isIntegerTy() || (wide(V) && pointerIntegersStored());
    if (isa<GlobalVariable>(V) || isa<AllocaInst>(V)) {
      // an object of the module: a step by bytes over it is byteStepObjects'; the integer of its address
      // moved by a distance and made a pointer again is a pointer whose object is not known here
      if (stepped && viaInt)
        return true;
      continue;
    }
    if (isa<Function>(V) || isa<ConstantData>(V))
      continue; // a function, null, a constant integer
    if (const auto *GA = dyn_cast<GlobalAlias>(V)) {
      from(GA->getAliasee(), false);
    } else if (const auto *G = dyn_cast<GEPOperator>(V)) {
      from(G->getPointerOperand(), byteStep(G));
    } else if (isa<IntToPtrInst>(V) ||
               (isa<ConstantExpr>(V) && cast<ConstantExpr>(V)->getOpcode() == Instruction::IntToPtr)) {
      from(cast<User>(V)->getOperand(0), false, true);
    } else if (isa<PtrToIntOperator>(V)) {
      from(cast<User>(V)->getOperand(0), false, false, true);
    } else if (isa<BitCastOperator>(V) || isa<AddrSpaceCastOperator>(V) || isa<FreezeInst>(V) ||
               isa<ZExtInst>(V) || isa<SExtInst>(V) || isa<TruncInst>(V)) {
      from(cast<User>(V)->getOperand(0), false);
    } else if (const auto *BO = dyn_cast<BinaryOperator>(V)) {
      // integer arithmetic on the integer of a pointer moves it by a distance, except adding,
      // subtracting or combining a constant zero
      unsigned op = BO->getOpcode();
      bool identity = false;
      for (const Value *Op : BO->operands())
        if (const auto *C = dyn_cast<ConstantInt>(Op); C && C->isZero() &&
            (op == Instruction::Add || op == Instruction::Sub || op == Instruction::Or || op == Instruction::Xor))
          identity = true;
      for (const Value *Op : BO->operands())
        if (!isa<ConstantInt>(Op))
          from(Op, !identity);
    } else if (const auto *PN = dyn_cast<PHINode>(V)) {
      for (const Value *In : PN->incoming_values())
        from(In, false);
    } else if (const auto *SL = dyn_cast<SelectInst>(V)) {
      from(SL->getTrueValue(), false);
      from(SL->getFalseValue(), false);
    } else if (const auto *A = dyn_cast<Argument>(V)) {
      const Function *F = A->getParent();
      unsigned i = A->getArgNo();
      for (const Use &U : F->uses())
        if (const auto *CB = dyn_cast<CallBase>(U.getUser()); CB && CB->isCallee(&U) && i < CB->arg_size())
          from(CB->getArgOperand(i), false);
      if (F->hasAddressTaken())
        for (const CallBase *CB : callsThroughPointers())
          if (i < CB->arg_size() && (CB->arg_size() == F->arg_size() || F->isVarArg()))
            from(CB->getArgOperand(i), false);
      if (open.count(F) && stepped && unknownCounts)
        return true; // other modules' callers
    } else if (const auto *CB = dyn_cast<CallBase>(V)) {
      const Function *G = calleeOf(CB);
      if (G && !G->isDeclaration()) {
        for (const BasicBlock &BB : *G)
          if (const auto *RI = dyn_cast<ReturnInst>(BB.getTerminator()); RI && RI->getReturnValue())
            from(RI->getReturnValue(), false);
      } else if (stepped && unknownCounts) {
        return true; // returned by a function with no code in the module, or by a call through a pointer
      }
    } else if (stepped && unknownCounts) {
      return true; // read back from memory, or anything else whose object is not known
    }
  }
  return false;
}

// Whether the module stores the integer of a pointer in memory (byteMoved): a store of an integer as wide as a
// pointer whose value, on its way back through integer arithmetic, casts, phis and selects, is the conversion
// of a pointer to an integer.
bool Engine::pointerIntegersStored() {
  if (ptrIntsKnown_)
    return ptrIntsStored_;
  ptrIntsKnown_ = true;
  const unsigned ptrBits = DL.getPointerSizeInBits();
  auto fromPointer = [](const Value *V) {
    std::vector<const Value *> work{V};
    std::set<const Value *> seen;
    while (!work.empty()) {
      const Value *X = work.back();
      work.pop_back();
      if (!seen.insert(X).second)
        continue;
      if (isa<PtrToIntOperator>(X))
        return true;
      if (isa<ZExtInst>(X) || isa<SExtInst>(X) || isa<TruncInst>(X) || isa<FreezeInst>(X) || isa<BinaryOperator>(X))
        for (const Value *Op : cast<User>(X)->operands())
          work.push_back(Op);
      else if (const auto *PN = dyn_cast<PHINode>(X))
        work.insert(work.end(), PN->incoming_values().begin(), PN->incoming_values().end());
      else if (const auto *SL = dyn_cast<SelectInst>(X))
        work.insert(work.end(), {SL->getTrueValue(), SL->getFalseValue()});
    }
    return false;
  };
  for (const Function &F : M)
    if (!F.isDeclaration())
      for (const Instruction &I : instructions(F))
        for (const Value *V : storedValues(&I))
          if (V->getType()->isIntegerTy() && V->getType()->getIntegerBitWidth() >= ptrBits && fromPointer(V))
            return ptrIntsStored_ = true;
  return ptrIntsStored_ = false;
}

// The values an instruction stores in memory: the value of a store, an atomic exchange or a compare-and-
// exchange, and the pointers and integers of an aggregate stored whole (its inserted values).
std::vector<const Value *> Engine::storedValues(const Instruction *I) {
  const Value *V = nullptr;
  if (const auto *S = dyn_cast<StoreInst>(I))
    V = S->getValueOperand();
  else if (const auto *A = dyn_cast<AtomicRMWInst>(I))
    V = A->getValOperand();
  else if (const auto *C = dyn_cast<AtomicCmpXchgInst>(I))
    V = C->getNewValOperand();
  std::vector<const Value *> out;
  std::vector<const Value *> work;
  if (V)
    work.push_back(V);
  while (!work.empty()) {
    const Value *X = work.back();
    work.pop_back();
    if (const auto *IV = dyn_cast<InsertValueInst>(X)) {
      work.push_back(IV->getAggregateOperand());
      work.push_back(IV->getInsertedValueOperand());
    } else if (X->getType()->isPointerTy() || X->getType()->isIntegerTy()) {
      out.push_back(X);
    }
  }
  return out;
}

// Byte arithmetic over an object that is not an array of bytes (collectUnplacedWrites,
// and the reads of the escape judgment): the objects the pointer D may step over by a
// byte index not constant. A pointer to a character type may step over every byte of
// the object it designates (C11 6.3.2.3p7), but Pass 4 places such a step in the first
// array of bytes the object starts with, or does not place it (`(uint8 *)&G + i` is
// indexed as G's first byte array, element i). Found on D's way back through offsets,
// casts, phis and selects, from a parameter to the arguments of the module's calls of
// its function (and of every call through a pointer with as many arguments, when its
// address is taken), and from a call of a function of the module to the pointers it
// returns (as pointerObjects): each step by one byte with an index not constant, and
// each pointer a loop advances by bytes (a phi that comes back to itself through a step by
// one byte: the constant step repeated), whose start (before steps by a constant number of
// bytes) is an address in an object designating something other than a byte of an array of
// bytes. A pointer read from memory is not followed (a write through it is not placed
// anyway: collectUnplacedWrites).
void Engine::byteStepObjects(const Value *D, std::set<const Value *> &over) {
  auto byteStep = [&](const GEPOperator *G) {
    Type *st = G->getSourceElementType();
    return G->getNumIndices() == 1 && st->isSized() && DL.getTypeAllocSize(st) == 1;
  };
  // the objects a step starting at R may walk over: R (before steps by a constant number of
  // bytes) designates something other than a byte of an array of bytes
  auto startOver = [&](const Value *R) {
    for (std::set<const Value *> back; back.insert(R).second;) { // (an operand may refer to itself in dead code)
      const auto *C = dyn_cast<GEPOperator>(R);
      if (C && byteStep(C) && isa<ConstantInt>(C->idx_begin()->get()))
        R = C->getPointerOperand();
      else if (isa<BitCastOperator>(R) || isa<AddrSpaceCastOperator>(R))
        R = cast<User>(R)->getOperand(0);
      else
        break;
    }
    for (const PV &p : evalPtr(R, nullptr, B.maxDepth)) {
      if (!p.isAddr)
        continue;
      const PBase &b = *p.a.base;
      const Value *O = b.kind == PBase::Global ? (const Value *)b.gv : b.kind == PBase::Local ? (const Value *)b.ai : nullptr;
      if (!O || (isa<GlobalVariable>(O) && cast<GlobalVariable>(O)->isConstant()))
        continue;
      Type *t = p.a.curTy;
      bool byteArray = t && ((t->isArrayTy() && DL.getTypeAllocSize(t->getArrayElementType()) == 1) ||
                             (t->isSized() && DL.getTypeAllocSize(t) == 1 && !p.a.path.empty() &&
                              (p.a.path.back().kind == Step::Index || p.a.path.back().kind == Step::Any) &&
                              p.a.path.back().stride == 1));
      if (!byteArray)
        over.insert(O);
    }
  };
  // Whether V comes back to the phi PN through offsets, casts, selects and phis with a step
  // by one byte on the way (a pointer a loop advances by bytes: `*q++`, `q += n`; a constant
  // step repeated by the loop is a step by an index not constant).
  auto loopsBack = [&](const Value *V, const PHINode *PN) {
    std::vector<std::pair<const Value *, bool>> w{{V, false}};
    std::set<std::pair<const Value *, bool>> met;
    while (!w.empty()) {
      auto [X, stepped] = w.back();
      w.pop_back();
      if (X == PN) {
        if (stepped)
          return true;
        continue;
      }
      if (!met.insert({X, stepped}).second)
        continue;
      if (const auto *G = dyn_cast<GEPOperator>(X))
        w.push_back({G->getPointerOperand(), stepped || byteStep(G)});
      else if (isa<BitCastOperator>(X) || isa<AddrSpaceCastOperator>(X) || isa<FreezeInst>(X))
        w.push_back({cast<User>(X)->getOperand(0), stepped});
      else if (const auto *SL = dyn_cast<SelectInst>(X)) {
        w.push_back({SL->getTrueValue(), stepped});
        w.push_back({SL->getFalseValue(), stepped});
      } else if (const auto *P2 = dyn_cast<PHINode>(X)) {
        for (const Value *In : P2->incoming_values())
          w.push_back({In, stepped});
      }
    }
    return false;
  };
  std::vector<const Value *> work{D};
  std::set<const Value *> seen;
  while (!work.empty()) {
    const Value *V = work.back();
    work.pop_back();
    if (!seen.insert(V).second)
      continue;
    if (const auto *PN = dyn_cast<PHINode>(V)) {
      // a pointer a loop advances by bytes: it steps from each start (an incoming value that
      // does not come back to the phi) by an index not constant
      std::vector<const Value *> starts;
      bool loop = false;
      for (const Value *In : PN->incoming_values()) {
        if (loopsBack(In, PN))
          loop = true;
        else
          starts.push_back(In);
        work.push_back(In);
      }
      if (loop)
        for (const Value *S : starts)
          startOver(S);
      continue;
    }
    if (const auto *SL = dyn_cast<SelectInst>(V)) {
      work.push_back(SL->getTrueValue());
      work.push_back(SL->getFalseValue());
      continue;
    }
    if (isa<BitCastOperator>(V) || isa<AddrSpaceCastOperator>(V) || isa<FreezeInst>(V)) {
      work.push_back(cast<User>(V)->getOperand(0));
      continue;
    }
    if (const auto *GA = dyn_cast<GlobalAlias>(V)) {
      work.push_back(GA->getAliasee());
      continue;
    }
    if (const auto *A = dyn_cast<Argument>(V)) {
      const Function *F = A->getParent();
      unsigned i = A->getArgNo();
      for (const Use &U : F->uses())
        if (const auto *CB = dyn_cast<CallBase>(U.getUser()); CB && CB->isCallee(&U) && i < CB->arg_size())
          work.push_back(CB->getArgOperand(i));
      if (F->hasAddressTaken())
        for (const CallBase *CB : callsThroughPointers())
          if (i < CB->arg_size() && (CB->arg_size() == F->arg_size() || F->isVarArg()))
            work.push_back(CB->getArgOperand(i));
      continue;
    }
    if (const auto *CB = dyn_cast<CallBase>(V)) {
      if (const Function *G = calleeOf(CB); G && !G->isDeclaration())
        for (const BasicBlock &BB : *G)
          if (const auto *RI = dyn_cast<ReturnInst>(BB.getTerminator()); RI && RI->getReturnValue())
            work.push_back(RI->getReturnValue());
      continue;
    }
    const auto *G = dyn_cast<GEPOperator>(V);
    if (!G)
      continue;
    work.push_back(G->getPointerOperand());
    if (!byteStep(G) || isa<ConstantInt>(G->idx_begin()->get()))
      continue;
    startOver(G->getPointerOperand());
  }
}

// Whether `size` bytes at A run past the member or array element its path designates
// (collectUnplacedWrites, and the reads of the escape judgment). Pass 4 compares a write's
// path with a read's step by step when either has a variable index (relation): at the
// first step where they differ, two members or two elements do not overlap. So the bytes
// of a write of known size beyond the member it starts in (`memset(&G.Count, c, 64)`), or
// beyond the element (a copy of two rows into row 1), are not matched with the reads of
// the cells they reach. The innermost member or element is followed on the object's type;
// a member's room runs to the next member (its padding included). A trailing first element
// is not a step of its own (an array and its first element have the same address: a copy
// of the whole array through it stays in the array). A path the type does not follow (a
// byte offset step) is left to relation, which takes a difference there as overlapping.
// A negative size (a copy, fill or string of a length not known) may run past whatever A
// designates short of the whole object.
bool Engine::pastMember(const Addr &A, int64_t size) const {
  if (size == 0 || !A.base)
    return false;
  const PBase &b = *A.base;
  Type *T = b.kind == PBase::Global ? b.gv->getValueType() : b.kind == PBase::Local ? b.ai->getAllocatedType() : nullptr;
  if (!T || !T->isSized())
    return false;
  if (indexOutside(A))
    return true; // a constant index outside its array: its bytes are elsewhere in the object
  size_t n = A.path.size();
  while (n > 0 && A.path[n - 1].kind == Step::Index && A.path[n - 1].n == 0)
    --n;
  if (n == 0)
    return false; // the whole object
  if (size < 0)
    return true; // a length not known: it may run past what the address designates
  int64_t lo = 0, end = (int64_t)DL.getTypeAllocSize(T);
  for (size_t i = 0; i < n; ++i) {
    const Step &st = A.path[i];
    if (st.kind == Step::Field) {
      auto *ST = dyn_cast<StructType>(T);
      if (!ST || st.n < 0 || (uint64_t)st.n >= ST->getNumElements())
        return false;
      const StructLayout *SL = DL.getStructLayout(ST);
      int64_t base = lo;
      lo = base + (int64_t)SL->getElementOffset(st.n);
      end = base + (int64_t)((uint64_t)st.n + 1 < ST->getNumElements() ? SL->getElementOffset(st.n + 1)
                                                                        : SL->getSizeInBytes());
      if (end < lo + (int64_t)DL.getTypeAllocSize(ST->getElementType(st.n)))
        end = lo + (int64_t)DL.getTypeAllocSize(ST->getElementType(st.n)); // (a union: members at one place)
      T = ST->getElementType(st.n);
    } else if (st.kind == Step::Index || st.kind == Step::Any) {
      auto *AT = dyn_cast<ArrayType>(T);
      if (!AT)
        return false;
      int64_t es = (int64_t)DL.getTypeAllocSize(AT->getElementType());
      int64_t k = st.kind == Step::Index ? st.n : (int64_t)AT->getNumElements() - 1; // a variable index: the last element
      lo += k * es;
      end = lo + es;
      T = AT->getElementType();
    } else {
      return false;
    }
    if (!T->isSized())
      return false;
  }
  return lo + size > end;
}

// Writes the analysis does not place (UnplacedWrites, engine.h; item 4 of the known
// gaps in design.md 3.10): every write of the index (writeDsts_: stores, copies and
// fills, library and model writes, and the writes of calls to functions with no code
// in the module or through a pointer not bound, through their pointer arguments). A
// destination alternative is placed when it is an address in an object of the module
// (indexed under it), null, a parameter alternative that stands for other modules'
// callers (their pointers do not point into the module's objects but through members
// given to them, under the member-extent assumption), or a pointer another module
// returns. Any other alternative (pointer arithmetic not read, a pointer made from an
// integer, the result of a call through a pointer: the alternatives Pass 4 does not
// index; a parameter or call cut at the depth bound: indexed under the parameter or
// call, not under the object; a pointer read from memory: indexed under the cell it was
// read from, not under the object it points into, counted in throughLoaded) is not
// placed; the objects it may hit are found by pointerObjects (a pointer read from memory
// may point into any object whose address is kept in memory: `anywhere`; moved by a byte
// distance, anywhere in such an object: `movedByBytes`, byteMoved). A step by a
// byte index over an object that is not an array of bytes is not placed in that object
// either (byteStepObjects), nor are the bytes of a write of known size past the member or
// element its address designates (pastMember: Pass 4 does not match them).
void Engine::collectUnplacedWrites() {
  unplaced = UnplacedWrites();
  auto siteText = [](const Instruction *I) {
    std::string s = I->getFunction()->getName().str();
    if (const DebugLoc &L = I->getDebugLoc())
      s = cleanFile(L->getFilename()) + ":" + std::to_string(L.getLine());
    return s;
  };
  // writes of a known size past the member or element they start in (pastMember), and copies,
  // fills and strings of a length not known into less than a whole object, by instruction
  std::map<const Instruction *, std::set<const Value *>> past;
  std::set<const Instruction *> lengthUnknown, outsideIdx;
  for (const auto &kv : windex)
    for (const WEvent &E : kv.second) {
      const PBase &b = *E.dst.base;
      const Value *O = b.kind == PBase::Global ? (const Value *)b.gv : b.kind == PBase::Local ? (const Value *)b.ai : nullptr;
      if (!E.inst || !O || !E.only.empty() || (isa<GlobalVariable>(O) && cast<GlobalVariable>(O)->isConstant()))
        continue;
      bool lengthWrite = E.kind == WEvent::Copy || E.kind == WEvent::Memset || E.kind == WEvent::Fmt ||
                         E.kind == WEvent::BoundedString;
      // an address at a constant index outside its array (indexOutside): its bytes are not where its path
      // says, whatever writes there
      bool outside = indexOutside(E.dst);
      if (E.size < 0 && !lengthWrite && !outside)
        continue; // a store, a model API's out argument or a call given the address: its own extent
      if (outside || pastMember(E.dst, E.size)) {
        past[E.inst].insert(O);
        if (outside)
          outsideIdx.insert(E.inst);
        else if (E.size < 0)
          lengthUnknown.insert(E.inst);
      }
    }
  movedStores(unplaced.movedStores);
  std::set<std::pair<const Instruction *, const Value *>> done;
  for (const WriteDst &w : writeDsts_) {
    if (!w.inst || !done.insert({w.inst, w.ptr}).second)
      continue;
    bool notPlaced = false, loaded = false;
    for (const PV &p : evalPtr(w.ptr, nullptr, B.maxDepth)) {
      if (!p.isAddr) {
        // null writes nothing; a function's address designates code, not an object of the module
        notPlaced |= !(p.other && ((p.other->k == AV::Int && p.other->v == 0) || p.other->k == AV::Fn));
        continue;
      }
      const PBase &b = *p.a.base;
      if (b.kind == PBase::Deref) {
        loaded = notPlaced = true; // indexed under the cell the pointer was read from
        continue;
      }
      if (b.kind == PBase::Global || b.kind == PBase::Local)
        continue;
      if (b.kind == PBase::Param && b.cut.empty())
        continue;
      if (b.kind == PBase::Ret && b.cut.empty() && calleeOf(cast<CallBase>(b.inst)) &&
          calleeOf(cast<CallBase>(b.inst))->isDeclaration())
        continue;
      notPlaced = true;
    }
    std::set<const Value *> objs;
    byteStepObjects(w.ptr, objs);
    bool overObject = !objs.empty(), anywhere = false, pastOne = false;
    if (auto pm = past.find(w.inst); pm != past.end() && done.count({w.inst, nullptr}) == 0) {
      done.insert({w.inst, nullptr}); // (counted once per instruction)
      objs.insert(pm->second.begin(), pm->second.end());
      pastOne = true;
    }
    if (!notPlaced && !overObject && !pastOne)
      continue;
    ++unplaced.writes;
    unplaced.byCalls += w.call;
    unplaced.byteSteps += overObject;
    unplaced.throughLoaded += loaded;
    unplaced.pastMember += pastOne && !lengthUnknown.count(w.inst) && !outsideIdx.count(w.inst);
    unplaced.lengthNotKnown += pastOne && lengthUnknown.count(w.inst) && !outsideIdx.count(w.inst);
    unplaced.outsideArray += pastOne && outsideIdx.count(w.inst);
    if (notPlaced)
      pointerObjects(w.ptr, objs, anywhere);
    anywhere |= loaded; // a pointer read from memory: into any object whose address is kept there
    std::string site = siteText(w.inst);
    for (const Value *O : objs) {
      const auto *GV = dyn_cast<GlobalVariable>(O);
      if (GV && GV->isConstant())
        continue; // nothing writes a constant
      unplaced.objects[O].push_back(site);
    }
    if (anywhere) {
      unplaced.anywhere.push_back(site);
      // through a pointer moved by a byte distance, or through any pointer whose object is not known when such
      // a moved pointer (or its integer) is stored in memory: it may be read back before the write
      bool own = byteMoved(w.ptr);
      if (own)
        unplaced.movedOwn.push_back(site);
      if (own || !unplaced.movedStores.empty())
        unplaced.movedByBytes.push_back(site);
    }
  }
}

// The stores of a pointer whose object is not known moved by a byte distance, or of its integer
// (collectUnplacedWrites): such a pointer read back from memory may be anywhere in a variable whose addresses
// are kept in memory, whatever the write's own address shows on its way back.
void Engine::movedStores(std::vector<std::string> &sites) {
  for (const Function &F : M) {
    if (F.isDeclaration())
      continue;
    for (const Instruction &I : instructions(F))
      for (const Value *V : storedValues(&I))
        if (byteMoved(V, V->getType()->isIntegerTy())) {
          std::string s = F.getName().str();
          if (const DebugLoc &L = I.getDebugLoc())
            s = cleanFile(L->getFilename()) + ":" + std::to_string(L.getLine());
          sites.push_back(s);
          break;
        }
  }
}

// G2 (design.md 5): whether the size field of the message at H (an address in an
// object of the module, the message argument of a copies_by_size call CB) is shown
// to hold only sizes set by set_by calls with a constant size. Every writer of the
// field must be such a call with H itself as its message, or the object's
// initializer; the call CB itself writes nothing when the model says it reads only.
// Not shown (why): the object is seen by other modules; addresses into its member
// are kept in memory (writes through them are not placed: design.md 3.10); a write
// the analysis does not place may hit it; a set_by call with a size not constant or
// out of the field's range, or whose message may be another place over the field;
// any other writer (a store, a copy, a call to a function of another module such as
// one that stamps the time, ...). `size` is the largest size, `by` the set_by sites.
bool Engine::messageSizeShown(const CallBase *CB, const Addr &H, int64_t &size, std::string &by, std::string &why) {
  const MessageSizeModel &ms = msgSize;
  const PBase &b = *H.base;
  if ((b.kind != PBase::Global && b.kind != PBase::Local) || !constPath(H)) {
    why = "the message is not at a constant place in an object of the module";
    return false;
  }
  const Value *O = b.kind == PBase::Global ? (const Value *)b.gv : (const Value *)b.ai;
  if (b.kind == PBase::Global && !closedInternal(b.gv)) {
    why = "the message is in memory other modules see";
    return false;
  }
  int64_t f0 = pathOff(H) + ms.fieldOffset;
  Addr Fc;
  if (!cellAt(H.base, f0, Fc)) {
    why = "the size field is outside the object";
    return false;
  }
  // the top-level member that holds the message (by its byte distance from the object)
  std::set<unsigned> tops;
  bool one = topMembers(H, tops);
  if (b.kind == PBase::Global) {
    const Kept &k = keptMembers(b.gv);
    if (k.whole || !one || std::any_of(tops.begin(), tops.end(), [&](unsigned m) { return k.fields.count(m) > 0; })) {
      why = "addresses into the message's member are kept in memory (writes through them are not placed)";
      return false;
    }
  } else if (PointerMayBeCaptured(O, true, true)) {
    why = "the address of the message's object is kept in memory (writes through it are not placed)";
    return false;
  }
  if (!one ? unplacedMayHit(O, -1)
           : std::any_of(tops.begin(), tops.end(), [&](unsigned m) { return unplacedMayHit(O, (int64_t)m); })) {
    why = "a write the analysis does not place may hit the size field";
    return false;
  }
  auto siteOf = [](const Instruction *I) {
    std::string s = I->getFunction()->getName().str();
    if (const DebugLoc &L = I->getDebugLoc())
      s = cleanFile(L->getFilename()) + ":" + std::to_string(L.getLine());
    return s;
  };
  std::vector<int64_t> sizes;
  std::set<const Instruction *> setters;
  // the set_by calls of the module whose message may be over the field
  for (const Function &F : M) {
    if (F.isDeclaration())
      continue;
    for (const Instruction &I : instructions(F)) {
      const auto *C = dyn_cast<CallBase>(&I);
      const Function *G = C ? calleeOf(C) : nullptr;
      auto sb = G ? ms.setBy.find(G->getName().str()) : ms.setBy.end();
      if (sb == ms.setBy.end() || sb->second.first >= C->arg_size())
        continue;
      bool here = false, elsewhere = false;
      for (const PV &p : evalPtr(C->getArgOperand(sb->second.first), nullptr, B.maxDepth)) {
        if (!p.isAddr) {
          elsewhere |= !(p.other && p.other->k == AV::Int && p.other->v == 0);
          continue;
        }
        const PBase &pb = *p.a.base;
        if (pb.kind == PBase::Global || pb.kind == PBase::Local) {
          const Value *PO = pb.kind == PBase::Global ? (const Value *)pb.gv : (const Value *)pb.ai;
          if (PO != O)
            continue;
          if (constPath(p.a) && pathOff(p.a) == pathOff(H))
            here = true;
          else
            elsewhere = true; // another place of the object: its clearing may cover the field
        } else if (pb.kind == PBase::Opaque || !pb.cut.empty()) {
          elsewhere = true; // a message whose place is not known
        }
        // (a parameter alternative for other modules' callers, a pointer another module returns or one read
        // from memory: not into this object, whose addresses are not kept, see above)
      }
      if (elsewhere) {
        why = "a size is set for a message whose place may cover the size field (" + siteOf(C) + ")";
        return false;
      }
      if (!here)
        continue;
      const auto *S = dyn_cast<ConstantInt>(C->getArgOperand(sb->second.second));
      if (!S || S->getSExtValue() < ms.sizeOffset || S->getSExtValue() > ms.fieldMax + ms.sizeOffset) {
        why = "the size is set to a value not constant or out of range (" + siteOf(C) + ")";
        return false;
      }
      sizes.push_back(S->getSExtValue());
      setters.insert(C);
      by += std::string(by.empty() ? "" : ", ") + siteOf(C) + " " + G->getName().str();
    }
  }
  // every other writer of the field in the index
  auto cp = calleeOf(CB) ? ms.copiesBySize.find(calleeOf(CB)->getName().str()) : ms.copiesBySize.end();
  auto it = windex.find(b.key);
  for (const WEvent &E : it == windex.end() ? std::vector<WEvent>() : it->second) {
    if (relation(E, Fc, ms.fieldBytes) == Rel::None)
      continue;
    if (E.inst && setters.count(E.inst))
      continue;
    if (E.inst == CB && cp != ms.copiesBySize.end() && cp->second.readsOnly)
      continue; // the copying call reads the message only (the model)
    why = "the size field has another writer";
    if (E.inst)
      why += " (" + siteOf(E.inst) + (isa<CallBase>(E.inst) && calleeOf(cast<CallBase>(E.inst))
                                          ? " " + calleeOf(cast<CallBase>(E.inst))->getName().str()
                                          : std::string()) + ")";
    return false;
  }
  // the initial value of the field (big-endian), plus the offset: a stack object has none that is known
  if (b.kind != PBase::Global || !b.gv->hasInitializer()) {
    why = "the initial value of the size field is not known";
    return false;
  }
  {
    int64_t v = 0;
    for (int64_t k = 0; k < ms.fieldBytes; ++k) {
      Constant *K = ConstantFoldLoadFromConst(const_cast<Constant *>(b.gv->getInitializer()),
                                              Type::getInt8Ty(M.getContext()), APInt(64, f0 + k), DL);
      const auto *CI = dyn_cast_or_null<ConstantInt>(K);
      if (!CI) {
        why = "the initial value of the size field is not read";
        return false;
      }
      v = (v << 8) | (int64_t)CI->getZExtValue();
    }
    sizes.push_back(v + ms.sizeOffset);
  }
  if (setters.empty()) {
    why = "no set_by call sets the size field";
    return false;
  }
  size = *std::max_element(sizes.begin(), sizes.end());
  return true;
}

// Whether a write the analysis does not place may change field `field` (-1: any)
// of object O: one derived from O itself, or one through a pointer whose object is
// not known while an address into that field of O is kept in memory or converted to
// an integer (a global: keptMembers; a local: its address may be captured). When such
// a pointer is moved by a byte distance anywhere in the module (byteMoved), a global
// with any kept address may be hit in any field: a character pointer may walk every
// byte of the variable that holds the kept member (C11 6.3.2.3p7, container_of).
bool Engine::unplacedMayHit(const Value *O, int64_t field) {
  if (const auto *GV = dyn_cast<GlobalVariable>(O); GV && GV->isConstant())
    return false;
  if (unplaced.objects.count(O))
    return true;
  if (unplaced.anywhere.empty())
    return false;
  if (const auto *GV = dyn_cast<GlobalVariable>(O)) {
    const Kept &k = keptMembers(GV);
    // a pointer whose object is not known moved by a byte distance may be anywhere in a variable
    // whose addresses are kept in memory (byteMoved), not only in the kept members
    if (!unplaced.movedByBytes.empty() && !k.fields.empty())
      return true;
    return k.whole || field < 0 || k.fields.count((unsigned)field);
  }
  return PointerMayBeCaptured(O, /*ReturnCaptures=*/true, /*StoreCaptures=*/true);
}

// The bindings the current index supports: for each indirect call whose
// target set is resolved, the targets whose parameters are bound to it.
Engine::Bindings Engine::decideIndirect(bool count) {
  struct Site {
    const CallBase *CB;
    TargetScan ts;
    bool resolved;
    bool notPlaced = false;
  };
  collectUnplacedWrites();
  std::vector<Site> sites;
  for (const Function &F : M) {
    if (F.isDeclaration())
      continue;
    for (const Instruction &I : instructions(F)) {
      const auto *CB = dyn_cast<CallBase>(&I);
      if (!CB || isa<IntrinsicInst>(CB) || calleeOf(CB) || CB->isInlineAsm())
        continue;
      Site st{CB, {}, false};
      AVp t = eval(CB->getCalledOperand(), nullptr, B.maxDepth);
      scanTarget(*t, CB, st.ts, 0);
      bool setAside = st.ts.outside || st.ts.extent;
      st.resolved = !st.ts.notAFunction && !st.ts.fns.empty() && (indirectRule == "module" || !setAside) &&
                    !st.ts.readOutside;
      // a write the analysis does not place may change the cells the target is read from
      for (const auto &o : st.ts.objs)
        if (unplacedMayHit(o.first, o.second)) {
          st.notPlaced = true;
          st.resolved = false;
        }
      sites.push_back(std::move(st));
    }
  }
  // Functions bound nowhere, and why: the address escapes; or a call that is
  // not bound can reach it (a call whose targets are not resolved and that has
  // as many arguments, a resolved call with another number of arguments, a
  // resolved call that is not bound).
  enum Why : uint8_t { Escapes, Unbound };
  std::map<const Function *, Why> excluded;
  knownTargets_.clear();
  lastEscaped_.clear();
  typeRuleSites_.clear();
  typeRuleCopies_.clear();
  distanceEscapes.clear(); // counted for the index the decision is made on (the last one is the one used)
  for (const Site &st : sites) {
    if (!st.resolved || st.ts.outside || st.ts.extent)
      continue;
    std::vector<const Function *> fns(st.ts.fns.begin(), st.ts.fns.end());
    if (std::none_of(fns.begin(), fns.end(), [](const Function *F) { return F->isDeclaration(); }))
      knownTargets_[st.CB] = std::move(fns);
  }
  for (const Function &F : M) {
    if (F.isDeclaration() || !F.hasAddressTaken())
      continue;
    if (addressEscapes(&F)) {
      excluded[&F] = Escapes;
      lastEscaped_[F.getName().str()] = lastEscapeWhy_;
      continue;
    }
    for (const Site &st : sites)
      if (!st.resolved && st.CB->arg_size() == F.arg_size())
        excluded.emplace(&F, Unbound);
  }
  auto mismatch = [](const Function *F, const CallBase *CB) {
    return F->arg_size() != CB->arg_size() || F->isVarArg();
  };
  for (const Site &st : sites)
    if (st.resolved)
      for (const Function *F : st.ts.fns)
        if (!F->isDeclaration() && mismatch(F, st.CB))
          excluded.emplace(F, Unbound);
  // A resolved call that is not bound keeps every target it reaches open;
  // that can leave other calls unbound in turn.
  auto bindable = [&](const Site &st, std::vector<const Function *> &fns) {
    bool all = true;
    fns.clear();
    for (const Function *F : st.ts.fns) {
      if (F->isDeclaration() || excluded.count(F))
        all = false;
      else
        fns.push_back(F);
    }
    // The call passes the object its target was read from: what the callee
    // writes there is only seen when every target is bound.
    if (st.ts.self && !all)
      fns.clear();
    return all;
  };
  for (bool changed = true; changed;) {
    changed = false;
    std::vector<const Function *> fns;
    for (const Site &st : sites) {
      if (!st.resolved)
        continue;
      bindable(st, fns);
      if (!fns.empty())
        continue;
      for (const Function *F : st.ts.fns)
        if (!F->isDeclaration())
          changed |= excluded.emplace(F, Unbound).second;
    }
  }
  Bindings out;
  for (const Site &st : sites) {
    if (count) {
      ind.closedAlts += st.ts.closed;
      if (st.ts.notAFunction || st.ts.fns.empty())
        ++ind.notAFunction;
      if (st.ts.outside)
        ++ind.outsideCallers;
      if (st.ts.extent)
        ++ind.unknownExtent;
      if (st.notPlaced)
        ++ind.writesNotPlaced;
      if (st.ts.readOutside)
        ++ind.readOutside;
    }
    if (!st.resolved) {
      if (count)
        ++ind.unresolved;
      continue;
    }
    std::vector<const Function *> fns;
    bool all = bindable(st, fns);
    if (count)
      for (const Function *F : st.ts.fns) {
        auto ex = excluded.find(F);
        if (F->isDeclaration())
          ++ind.declared;
        else if (mismatch(F, st.CB))
          ++ind.arity;
        else if (ex != excluded.end())
          ++(ex->second == Escapes ? ind.escapes : ind.unboundReach);
      }
    if (fns.empty()) {
      if (count) {
        ++ind.unresolved;
        ++(st.ts.self && !all ? ind.selfNotBound : ind.noTargetBound);
      }
      continue;
    }
    std::sort(fns.begin(), fns.end(), [](const Function *a, const Function *b) {
      return a->getName() < b->getName();
    });
    bool setAside = st.ts.outside || st.ts.extent;
    if (count) {
      ++ind.bound;
      ind.setAside += st.ts.outside + st.ts.extent;
    }
    // Only a call whose every target is bound and none of whose alternatives
    // was set aside writes through its targets alone; any other bound call
    // also keeps the writes of a call through a pointer (collectWrites).
    if (all && !setAside)
      out.complete.insert(st.CB);
    // A receiver-selected callback: each target is bound with the receiver
    // argument pinned to the rows whose callee field can hold that target.
    unsigned recv = 0;
    int64_t fieldOff = 0;
    if (!receiverOf(st.CB, recv, fieldOff) && receiverUnshown(st.CB)) {
      if (count) {
        ++ind.receiverSites;
        for (const Function *F : fns) {
          const std::string why = "argument in the callee's object not shown to be the receiver";
          ++ind.pinRefused;
          ++ind.pinRefusedBy[why];
          pinRefusals[{st.CB, F}] = why;
        }
      }
    } else if (receiverOf(st.CB, recv, fieldOff)) {
      if (count)
        ++ind.receiverSites;
      for (const Function *F : fns) {
        Pin pin;
        std::string why;
        if (!pinReceiver(st.CB, recv, fieldOff, F, pin, why)) {
          if (count) {
            ++ind.pinRefused;
            ++ind.pinRefusedBy[why];
            pinRefusals[{st.CB, F}] = why;
          }
        } else if (pin.rows.empty() && pin.key.empty()) {
          if (count)
            ++ind.pinNotNeeded;
        } else {
          if (count)
            ++ind.pinned;
          out.pins[{st.CB, F}] = std::move(pin);
        }
      }
    }
    out.targets[st.CB] = std::move(fns);
  }
  return out;
}

const Engine::Pin *Engine::pinOf(const CallBase *CB, const Function *F, unsigned idx) const {
  if (pins.empty() || calleeOf(CB))
    return nullptr;
  auto it = pins.find({CB, F});
  return it != pins.end() && it->second.arg == idx ? &it->second : nullptr;
}

// ---------------------------------------------------------------- receiver-selected callbacks
//
// A call `p->fn(p, ...)`: the callee is read from a field of the object that an
// argument points to. When p points into an array whose rows hold different
// functions in that field, a target F is only called with p pointing to a row
// whose field can hold F. The rows are shown from the writers of the field: the
// initializer, stores of F at a known row, and copies of whole rows whose source
// row is known (a constant row, or a row that advances together with the
// destination row: `T[i] = INIT[i]`, `*tw = INIT[k]; ++tw`). Anything else
// leaves the argument unpinned (design.md 3.12).

// The argument whose pointee holds the callee: the callee is loaded from that
// pointer plus a constant offset.
// Two pointer values computed the same way: one value, or address computations
// (GEPs) of one type over the same pointer with equal indexes (one value, equal
// constants, or the same widening of one value). `T[i].fn(&T[i])` computes the
// argument apart from the callee's address.
static bool sameAddress(const Value *a, const Value *b, int depth = 0) {
  a = a->stripPointerCasts();
  b = b->stripPointerCasts();
  if (a == b)
    return true;
  if (depth > Engine::kSameAddressDepth) {
    ++limitHit("same_address_depth");
    return false;
  }
  auto sameIndex = [](const Value *x, const Value *y) {
    if (x == y)
      return true;
    const auto *cx = dyn_cast<ConstantInt>(x), *cy = dyn_cast<ConstantInt>(y);
    if (cx && cy)
      return cx->getSExtValue() == cy->getSExtValue();
    const auto *ox = dyn_cast<CastInst>(x), *oy = dyn_cast<CastInst>(y);
    return ox && oy && ox->getOpcode() == oy->getOpcode() && ox->getOperand(0) == oy->getOperand(0) &&
           ox->getType() == oy->getType();
  };
  const auto *ga = dyn_cast<GEPOperator>(a), *gb = dyn_cast<GEPOperator>(b);
  if (!ga || !gb || ga->getSourceElementType() != gb->getSourceElementType() ||
      ga->getNumIndices() != gb->getNumIndices() || !sameAddress(ga->getPointerOperand(), gb->getPointerOperand(), depth + 1))
    return false;
  for (unsigned i = 1; i < ga->getNumOperands(); ++i)
    if (!sameIndex(ga->getOperand(i), gb->getOperand(i)))
      return false;
  return true;
}

bool Engine::receiverOf(const CallBase *CB, unsigned &arg, int64_t &fieldOff) const {
  const auto *LI = dyn_cast<LoadInst>(CB->getCalledOperand()->stripPointerCasts());
  if (!LI)
    return false;
  const Value *P = LI->getPointerOperand();
  APInt off(DL.getIndexTypeSizeInBits(P->getType()), 0);
  const Value *base = P->stripAndAccumulateConstantOffsets(DL, off, /*AllowNonInbounds=*/true);
  for (unsigned i = 0; i < CB->arg_size(); ++i)
    if (CB->getArgOperand(i)->getType()->isPointerTy() && sameAddress(CB->getArgOperand(i), base)) {
      arg = i;
      fieldOff = off.getSExtValue();
      return true;
    }
  return false;
}

// A call whose callee is read from memory and that passes a pointer into the
// object the callee was read from, without that pointer being shown to be the
// receiver: its targets are bound unpinned, and that is counted.
bool Engine::receiverUnshown(const CallBase *CB) const {
  const auto *LI = dyn_cast<LoadInst>(CB->getCalledOperand()->stripPointerCasts());
  if (!LI)
    return false;
  const Value *obj = getUnderlyingObject(LI->getPointerOperand());
  for (unsigned i = 0; i < CB->arg_size(); ++i)
    if (CB->getArgOperand(i)->getType()->isPointerTy() && getUnderlyingObject(CB->getArgOperand(i)) == obj)
      return true;
  return false;
}

// The location `off` bytes into the object of `base` (a global or a local), with
// the path the object's type gives.
bool Engine::cellAt(const PBaseP &base, int64_t off, Addr &out) {
  Type *root = base->kind == PBase::Global  ? base->gv->getValueType()
               : base->kind == PBase::Local ? base->ai->getAllocatedType()
                                            : nullptr;
  if (!root || !root->isSized() || off < 0 || off >= (int64_t)DL.getTypeAllocSize(root))
    return false;
  out = Addr();
  out.base = base;
  out.curTy = root;
  return addOffset(out, off) && pathOff(out) == off && constPath(out);
}

// Whether the function F may be the pointer held at the location C (a constant
// path in a global or a local): 1 yes, 0 no, -1 not shown (why). F is a function
// whose address does not leave the module, so writers that are not the module's
// own stores and copies (API out arguments, calls to other modules) cannot
// write it.
int Engine::cellMayHold(const Addr &C, const Function *F, std::string &why, int depth) {
  const PBase &b = *C.base;
  if (depth > kRowCopyDepth) {
    ++limitHit("row_copy_depth");
    why = "row copies nested too deep";
    return -1;
  }
  if ((b.kind != PBase::Global && b.kind != PBase::Local) || !constPath(C)) {
    why = "callee field not in an object of the module";
    return -1;
  }
  int64_t off = pathOff(C);
  Type *ptrTy = PointerType::get(M.getContext(), 0);
  int64_t psize = DL.getPointerSize();
  auto initHolds = [&](const GlobalVariable *GV, bool &read) {
    read = false;
    if (!GV->hasInitializer())
      return false;
    Constant *K = ConstantFoldLoadFromConst(const_cast<Constant *>(GV->getInitializer()), ptrTy,
                                            APInt(64, off, true), DL);
    if (!K)
      return false;
    read = true;
    return dyn_cast<Function>(K->stripPointerCasts()) == F;
  };
  if (b.kind == PBase::Global && b.gv->isConstant() && b.gv->hasDefinitiveInitializer()) {
    bool read = false;
    bool holds = initHolds(b.gv, read);
    if (!read) {
      why = "initializer not read at the callee field";
      return -1;
    }
    return holds ? 1 : 0;
  }
  int res = 0;
  if (b.kind == PBase::Global && b.gv->hasInitializer()) {
    bool read = false;
    if (initHolds(b.gv, read))
      res = 1;
    else if (!read) {
      why = "initializer not read at the callee field";
      return -1;
    }
  }
  auto it = windex.find(b.key);
  if (it == windex.end())
    return res;
  for (const WEvent &E : it->second) {
    Rel r = relation(E, C, psize);
    if (r == Rel::None)
      continue;
    switch (E.kind) {
    case WEvent::Store: {
      if (!mentionsFn(*eval(E.val, nullptr, B.maxDepth), F, 0))
        continue;
      if (r == Rel::Exact && constPath(E.dst) && pathOff(E.dst) == off) {
        res = 1;
        continue;
      }
      why = "a store of the function at a row that is not known";
      return -1;
    }
    case WEvent::Copy: {
      if (E.size < 0) {
        why = "a copy of unknown length over the callee field";
        return -1;
      }
      std::vector<Step> dp = canonPath(E.dst.path);
      int64_t d = 0;      // offset of the cell inside the copied bytes
      std::string var;    // the destination's variable row, when there is one
      int64_t row = -1;   // the row of C at that step
      if (constPath(E.dst)) {
        d = off - pathOff(E.dst);
      } else {
        size_t k = dp.size();
        for (size_t i = 0; i < dp.size(); ++i)
          if (dp[i].kind == Step::Any) {
            if (k != dp.size()) {
              why = "a copy into rows of nested arrays";
              return -1;
            }
            k = i;
          }
        // a copy of whole rows: the variable row is the last step and the copy is one row long
        if (k + 1 != dp.size() || E.size != dp[k].stride || dp[k].stride <= 0) {
          why = "a copy over the callee field that is not a copy of whole rows";
          return -1;
        }
        var = dp[k].vid;
        int64_t prefix = 0;
        for (size_t i = 0; i < k; ++i)
          prefix += dp[i].delta;
        // the row of C, from its offset (its path may stop above the row when the cell is
        // at the start of a row: a callee field at offset 0 of row 0)
        int64_t rel = off - prefix;
        if (dp[k].count > 0 && rel >= 0 && rel < (int64_t)dp[k].count * dp[k].stride) {
          row = rel / dp[k].stride;
          d = rel - row * dp[k].stride;
        } else if (k < C.path.size() && C.path[k].kind == Step::Index && C.path[k].stride == dp[k].stride) {
          row = C.path[k].n;
          d = rel - row * dp[k].stride;
        } else {
          why = "a copy over the callee field that is not a copy of whole rows";
          return -1;
        }
      }
      if (d < 0 || d + psize > E.size) {
        why = "a copy over the callee field that is not a copy of whole rows";
        return -1;
      }
      for (const PV &p : evalPtr(E.val, nullptr, B.maxDepth)) {
        if (!p.isAddr) {
          if (p.other && p.other->k == AV::Int && p.other->v == 0)
            continue;
          why = "a copy from a source that is not known";
          return -1;
        }
        Addr S = p.a;
        S.path = canonPath(S.path);
        if (!constPath(S)) {
          // the source row must be the destination's row
          size_t k = S.path.size();
          for (size_t i = 0; i < S.path.size(); ++i)
            if (S.path[i].kind == Step::Any) {
              if (k != S.path.size()) {
                why = "a copy from rows of nested arrays";
                return -1;
              }
              k = i;
            }
          Step &L = S.path[k];
          if (var.empty() || L.vid != var || k + 1 != S.path.size()) {
            why = "a copy whose source row is not shown to be the destination row";
            return -1;
          }
          if (L.count && (uint64_t)row >= L.count)
            continue; // the source has no such row: this copy does not write row `row`
          L.kind = Step::Index;
          L.n = row;
          L.delta = row * L.stride;
          L.var = nullptr;
          L.vid.clear();
        }
        Addr X;
        if (!cellAt(S.base, pathOff(S) + d, X)) {
          why = "a copy from a source that is not known";
          return -1;
        }
        int h = cellMayHold(X, F, why, depth + 1);
        if (h < 0)
          return -1;
        if (h > 0)
          res = 1;
      }
      continue;
    }
    case WEvent::Memset:
    case WEvent::Fmt:
    case WEvent::BoundedString:
    case WEvent::ApiOut:
    case WEvent::Escape:
      // bytes, strings, and writes of calls that do not have F's address
      continue;
    }
  }
  return res;
}

// The rows of the receiver argument at which the callee field can hold F. An
// empty pin with an empty key: the receiver designates no variable row (nothing
// to pin). false: the rows are not shown (why).
bool Engine::pinReceiver(const CallBase *CB, unsigned arg, int64_t fieldOff, const Function *F, Pin &pin,
                         std::string &why) {
  PVs out;
  bool pinnedSome = false;
  for (const PV &p : evalPtr(CB->getArgOperand(arg), nullptr, B.maxDepth)) {
    if (!p.isAddr) {
      if (p.other && p.other->k == AV::Int && p.other->v == 0)
        continue; // a null receiver: the call is not made through it
      why = "receiver is not an address";
      return false;
    }
    const PBase &b = *p.a.base;
    if (b.kind == PBase::Param) {
      if (b.fn && b.cut.empty() && !b.fn->hasLocalLinkage() && closedCallers(b.fn))
        continue; // no other module of the build calls that function
      why = "receiver from a caller in another module";
      return false;
    }
    if (b.kind != PBase::Global && b.kind != PBase::Local) {
      why = "receiver not in an object of the module";
      return false;
    }
    std::vector<Step> path = canonPath(p.a.path);
    size_t k = path.size();
    for (size_t i = 0; i < path.size(); ++i)
      if (path[i].kind == Step::Any) {
        if (k != path.size()) {
          why = "receiver in rows of nested arrays";
          return false;
        }
        k = i;
      }
    if (k == path.size()) {
      out.push_back(p); // a constant row or a single object
      continue;
    }
    if (k + 1 != path.size()) {
      why = "receiver below a variable row";
      return false;
    }
    const Step &L = path[k];
    if (L.count == 0 || L.count > kReceiverRows || L.stride <= 0) {
      if (L.count > kReceiverRows)
        ++limitHit("receiver_rows");
      why = "receiver row count not known";
      return false;
    }
    for (uint64_t r = 0; r < L.count; ++r) {
      PV q = p;
      q.a.path = path;
      Step &S = q.a.path[k];
      S.kind = Step::Index;
      S.n = r;
      S.delta = (int64_t)r * S.stride;
      S.var = nullptr;
      S.vid.clear();
      Addr C;
      if (!cellAt(q.a.base, pathOff(q.a) + fieldOff, C)) {
        why = "callee field not in the receiver's object";
        return false;
      }
      int h = cellMayHold(C, F, why, 0);
      if (h < 0)
        return false;
      if (h > 0)
        out.push_back(std::move(q));
    }
    pinnedSome = true;
  }
  if (!pinnedSome)
    return true; // nothing to pin
  std::vector<std::string> keys;
  for (const PV &p : out)
    keys.push_back(addrKey(p.a));
  std::sort(keys.begin(), keys.end());
  pin.arg = arg;
  pin.rows = std::move(out);
  pin.key = "rows:";
  for (const std::string &k : keys)
    pin.key += k + ";";
  return true;
}

// ---------------------------------------------------------------- matching

// The key of a base with every index of its pointer cells written "[*]".
std::string Engine::starKey(const PBase &b) const {
  if (b.kind != PBase::Deref)
    return b.key;
  const Addr &L = *b.ptrLoc;
  std::string k = "*(" + starKey(*L.base);
  for (const Step &s : canonPath(L.path)) {
    switch (s.kind) {
    case Step::Field:
      k += ".f" + std::to_string(s.n);
      break;
    case Step::Index:
    case Step::Any:
      k += "[*]";
      break;
    case Step::Offset:
      k += "+" + std::to_string(s.n);
      break;
    }
  }
  return k + ")";
}

// Two pointer cells that may be one: the same steps from the same root,
// except that where one takes a constant element the other may take a
// variable index over elements of the same size. Two different constant
// elements are two cells.
bool Engine::cellsMayMeet(const PBase &w, const PBase &r) const {
  if (w.kind != r.kind)
    return false;
  if (w.kind != PBase::Deref)
    return w.key == r.key;
  const Addr &a = *w.ptrLoc, &b = *r.ptrLoc;
  if (!cellsMayMeet(*a.base, *b.base))
    return false;
  std::vector<Step> pa = canonPath(a.path), pb = canonPath(b.path);
  if (pa.size() != pb.size())
    return false;
  for (size_t i = 0; i < pa.size(); ++i) {
    const Step &x = pa[i], &y = pb[i];
    bool xi = x.kind == Step::Index || x.kind == Step::Any;
    bool yi = y.kind == Step::Index || y.kind == Step::Any;
    if (xi && yi) {
      if (x.stride <= 0 || x.stride != y.stride)
        return false;
      if (x.kind == Step::Index && y.kind == Step::Index && x.n != y.n)
        return false;
    } else if (x.kind != y.kind || x.n != y.n) {
      return false;
    }
  }
  return true;
}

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
  if (!E.only.empty()) {
    // a writer kept for some byte ranges of its variable only
    StartRange r = startRange(R.path);
    if (r.hiKnown && rsize >= 0 &&
        std::none_of(E.only.begin(), E.only.end(),
                     [&](const std::pair<int64_t, int64_t> &o) { return r.lo < o.second && o.first < r.hi + rsize; }))
      return Rel::None;
  }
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
  int i = 0;
  for (; i < kStringTypeDepth && t; ++i) {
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
  if (room < 0 && i == kStringTypeDepth && t)
    ++limitHit("string_type_depth"); // not read as a string: the value is not known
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
