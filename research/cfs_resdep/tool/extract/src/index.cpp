// Module-wide facts gathered before evaluation: call sites, names of local
// variables, API call ids and the index of memory writes.
#include "engine.h"

#include "llvm/Analysis/ConstantFolding.h"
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
  PVs dsts = evalPtr(ptr, nullptr, B.maxDepth);
  for (PV &p : dsts) {
    if (!p.isAddr || p.a.base->kind == PBase::Opaque)
      continue;
    WEvent e = E;
    e.dst = p.a;
    if (p.a.base->kind == PBase::Deref)
      windexStar[starKey(*p.a.base)].push_back(e);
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
  callSites.clear();
  open.clear();
  windex.clear();
  windexStar.clear();
  boundTargets = bound.targets;
  boundAll = bound.complete;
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
  for (const Function &F : M)
    if (!F.isDeclaration() && (!F.hasLocalLinkage() || (F.hasAddressTaken() && !boundFns.count(&F))))
      open.insert(&F);
  for (const Function &F : M)
    if (!F.isDeclaration())
      collectWrites(F);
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
  if (ind.sites == 0)
    return;
  bool settled = false;
  for (int pass = 0; pass < 4 && !settled; ++pass) {
    Bindings next = decideIndirect(false);
    settled = next == bound;
    if (settled)
      break;
    bound = std::move(next);
    resetEvaluation();
    buildIndex(bound);
    ++ind.passes;
  }
  if (!settled && !(decideIndirect(false) == bound)) {
    // not settled: no binding is kept
    ind.notStable = 1;
    bound = Bindings();
    resetEvaluation();
    buildIndex(bound);
    ++ind.passes;
  }
  decideIndirect(true); // the counts of the index that is used
  resetEvaluation();
}

// ---------------------------------------------------------------- indirect calls

struct Engine::TargetScan {
  std::set<const Function *> fns;
  bool notAFunction = false;
  unsigned outside = 0; // alternatives through a parameter of a function other modules may call
  unsigned extent = 0;  // writers of unknown extent
  unsigned self = 0;    // the call passes the object that holds the pointer to its own target
};

// The functions an indirect call can reach, from the value of its callee pointer.
void Engine::scanTarget(const AV &a, const CallBase *site, TargetScan &ts, int depth) {
  if (depth > 32 || !a.cut.empty()) {
    ts.notAFunction = true;
    return;
  }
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
    if (outsideParam(a))
      ++ts.outside;
    else
      ts.notAFunction = true;
    return;
  case AV::Load: {
    if (a.baseAV && outsideParam(*a.baseAV)) {
      // the object comes from a caller in another module
      ++ts.outside;
      return;
    }
    // A global that is only declared here is written by other modules.
    const PBase *b = a.addr ? a.addr->base.get() : nullptr;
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
  if (depth > 32 || !a.cut.empty())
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

bool Engine::mayLoadFunction(const LoadInst *LI, const Function *F) {
  if (LI->getType()->isAggregateType())
    return true;
  if (!LI->getType()->isPointerTy())
    return false;
  return mentionsFn(*eval(LI, nullptr, B.maxDepth), F, 0);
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
// copying it into memory other modules see.
bool Engine::addressEscapes(const Function *F) {
  std::set<const Value *> carriers, pointers;
  std::vector<const Value *> cw, pw;
  bool esc = false;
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
      if (!(isa<AllocaInst>(O) || (GV && GV->hasLocalLinkage())))
        esc = true;
      else
        pointer(O);
    }
  };
  carrier(F);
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
          esc = true; // passed as an argument
        } else if (const auto *SI = dyn_cast<StoreInst>(U)) {
          if (SI->getPointerOperand() == V)
            esc = true;
          else
            holder(SI->getPointerOperand());
        } else if (isa<ICmpInst>(U)) {
          continue;
        } else if (const auto *GV = dyn_cast<GlobalVariable>(U)) {
          holder(GV); // in the initializer
        } else if (isa<ConstantAggregate>(U) || isa<ConstantExpr>(U) || isa<PHINode>(U) || isa<SelectInst>(U) ||
                   isa<BitCastInst>(U) || isa<AddrSpaceCastInst>(U) || isa<InsertValueInst>(U) ||
                   isa<ExtractValueInst>(U) || isa<FreezeInst>(U)) {
          carrier(U);
        } else {
          esc = true; // returned, converted, ...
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
      } else if (const auto *SI = dyn_cast<StoreInst>(U)) {
        if (SI->getValueOperand() == P)
          esc = true; // the address of the object is kept in memory
      } else if (isa<ICmpInst>(U)) {
        continue;
      } else if (const auto *MT = dyn_cast<MemTransferInst>(U)) {
        if (MT->getRawSource() == P)
          holder(MT->getRawDest()); // copied into another object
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
          esc = true;
          break;
        }
        for (const Function *G : callees) {
          if (G->isDeclaration() || G->isVarArg()) {
            esc = true;
            break;
          }
          for (unsigned i = 0; i < CB->arg_size(); ++i)
            if (CB->getArgOperand(i) == P) {
              if (i < G->arg_size())
                pointer(G->getArg(i));
              else
                esc = true;
            }
        }
      } else {
        esc = true; // returned, converted to an integer, kept in an aggregate, ...
      }
    }
  }
  return esc;
}

// The bindings the current index supports: for each indirect call whose
// target set is resolved, the targets whose parameters are bound to it.
Engine::Bindings Engine::decideIndirect(bool count) {
  struct Site {
    const CallBase *CB;
    TargetScan ts;
    bool resolved;
  };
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
      st.resolved = !st.ts.notAFunction && !st.ts.fns.empty() && (indirectRule == "module" || !setAside);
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
      if (st.ts.notAFunction || st.ts.fns.empty())
        ++ind.notAFunction;
      if (st.ts.outside)
        ++ind.outsideCallers;
      if (st.ts.extent)
        ++ind.unknownExtent;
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
    out.targets[st.CB] = std::move(fns);
  }
  return out;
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
