// Output sections: functions, calls, API call sites with their arguments,
// result tests and guards, parameter flows, globals and run parameters.
#include "engine.h"

#include "llvm/Analysis/LoopInfo.h"
#include "llvm/Analysis/PostDominators.h"
#include "llvm/IR/Constants.h"
#include "llvm/IR/DebugInfoMetadata.h"
#include "llvm/IR/Dominators.h"
#include "llvm/IR/InstIterator.h"
#include "llvm/IR/IntrinsicInst.h"

using namespace llvm;

namespace resdep {

static const Function *calleeOf(const CallBase *CB) {
  return dyn_cast<Function>(CB->getCalledOperand()->stripPointerCasts());
}

static const char *predName(CmpInst::Predicate p, bool &uns) {
  uns = false;
  switch (p) {
  case CmpInst::ICMP_EQ: return "eq";
  case CmpInst::ICMP_NE: return "ne";
  case CmpInst::ICMP_SLT: return "lt";
  case CmpInst::ICMP_SLE: return "le";
  case CmpInst::ICMP_SGT: return "gt";
  case CmpInst::ICMP_SGE: return "ge";
  case CmpInst::ICMP_ULT: uns = true; return "lt";
  case CmpInst::ICMP_ULE: uns = true; return "le";
  case CmpInst::ICMP_UGT: uns = true; return "gt";
  case CmpInst::ICMP_UGE: uns = true; return "ge";
  default: return nullptr;
  }
}

static const char *linkageName(const GlobalValue &G) {
  switch (G.getLinkage()) {
  case GlobalValue::ExternalLinkage: return "external";
  case GlobalValue::InternalLinkage: return "internal";
  case GlobalValue::PrivateLinkage: return "private";
  case GlobalValue::WeakAnyLinkage:
  case GlobalValue::WeakODRLinkage:
  case GlobalValue::ExternalWeakLinkage: return "weak";
  case GlobalValue::LinkOnceAnyLinkage:
  case GlobalValue::LinkOnceODRLinkage: return "linkonce";
  case GlobalValue::CommonLinkage: return "common";
  case GlobalValue::AvailableExternallyLinkage: return "available_externally";
  case GlobalValue::AppendingLinkage: return "appending";
  }
  return "external";
}

// ---------------------------------------------------------------- functions, calls

void Engine::emitFunctions(std::string &o) {
  o += "\"functions\":[";
  bool first = true;
  for (const Function &F : M) {
    if (F.isDeclaration())
      continue;
    o += first ? "\n" : ",\n";
    first = false;
    o += "{\"name\":";
    jsonStr(o, F.getName());
    const DISubprogram *SP = F.getSubprogram();
    o += ",\"file\":";
    jsonStr(o, SP ? cleanFile(SP->getFilename()) : "");
    o += ",\"line\":" + std::to_string(SP ? SP->getLine() : 0);
    o += ",\"linkage\":";
    jsonStr(o, linkageName(F));
    if (SP && SP->getName() != F.getName()) {
      o += ",\"src_name\":";
      jsonStr(o, SP->getName());
    }
    o += "}";
  }
  o += "\n]";
}

static void putCallGuards(Engine &E, const CallBase *CB, DominatorTree &DT, std::string &o);

// The loops around an instruction, innermost first, as the positions of their header blocks: the <b> of
// the counter names "<function>:iv<b>:<c>:<s>". A loop is a natural loop of LoopInfo.
static void putLoops(Engine &E, const Instruction *I, LoopInfo &LI, std::string &o) {
  o += ",\"loops\":[";
  bool first = true;
  for (const Loop *L = LI.getLoopFor(I->getParent()); L; L = L->getParentLoop()) {
    if (!first)
      o += ",";
    first = false;
    o += std::to_string(E.blockOrd(L->getHeader()));
  }
  o += "]";
}

void Engine::emitCalls(std::string &o) {
  o += "\"calls\":[";
  bool first = true;
  KindScope ks(*this, 0);
  const Function *domF = nullptr;
  std::unique_ptr<DominatorTree> DT;
  std::unique_ptr<LoopInfo> LI;
  for (const Function &F : M) {
    if (F.isDeclaration())
      continue;
    for (const Instruction &I : instructions(F)) {
      const auto *CB = dyn_cast<CallBase>(&I);
      if (!CB || isa<IntrinsicInst>(CB))
        continue;
      const Function *G = calleeOf(CB);
      o += first ? "\n" : ",\n";
      first = false;
      o += "{\"caller\":";
      jsonStr(o, F.getName());
      o += ",\"callee\":";
      if (G)
        jsonStr(o, G->getName());
      else
        o += "null";
      o += ",\"site\":";
      putSite(o, siteOf(CB));
      o += G ? ",\"indirect\":false" : ",\"indirect\":true";
      o += ",\"fn_args\":[";
      bool f2 = true;
      for (unsigned i = 0; i < CB->arg_size(); ++i) {
        const auto *FA = dyn_cast<Function>(CB->getArgOperand(i)->stripPointerCasts());
        if (!FA)
          continue;
        if (!f2)
          o += ",";
        f2 = false;
        o += "{\"index\":" + std::to_string(i) + ",\"fn\":";
        jsonStr(o, FA->getName());
        o += "}";
      }
      o += "]";
      if (!G) {
        o += ",\"target\":";
        putAV(o, *eval(CB->getCalledOperand(), nullptr, B.maxDepth));
        // the functions whose parameters are bound to this call (design.md 3.3)
        auto bt = boundTargets.find(CB);
        if (bt != boundTargets.end()) {
          o += ",\"bound\":[";
          for (size_t i = 0; i < bt->second.size(); ++i) {
            if (i)
              o += ",";
            jsonStr(o, bt->second[i]->getName());
          }
          o += "]";
        }
      }
      if (G && !G->isDeclaration() && !apis.count(G->getName().str())) {
        // the conditions under which a function of the module is called (design.md 3.10)
        if (&F != domF) {
          domF = &F;
          DT = std::make_unique<DominatorTree>(const_cast<Function &>(F));
          LI = std::make_unique<LoopInfo>(*DT);
        }
        KindScope kg(*this, 1);
        bool wasCounting = counting;
        counting = false;
        putCallGuards(*this, CB, *DT, o);
        counting = wasCounting;
        // the loops of the caller around the call site
        putLoops(*this, CB, *LI, o);
      }
      o += "}";
    }
  }
  o += "\n]";
}

// ---------------------------------------------------------------- result tests

namespace {
struct Test {
  std::string op;
  bool uns = false;
  AVp rhs;
  Site site;
  bool viaPhi = false;
};

CmpInst::Predicate swapPred(CmpInst::Predicate p) { return CmpInst::getSwappedPredicate(p); }
} // namespace

static void resultTests(Engine &E, const CallBase *CB, std::vector<Test> &tests, bool &returned) {
  std::vector<std::pair<const Value *, bool>> work{{CB, false}};
  std::set<const Value *> seen{CB};
  const Function *F = CB->getFunction();
  auto push = [&](const Value *V, bool phi) {
    if (seen.insert(V).second)
      work.push_back({V, phi});
  };
  while (!work.empty()) {
    auto [V, viaPhi] = work.back();
    work.pop_back();
    for (const User *U : V->users()) {
      if (const auto *IC = dyn_cast<ICmpInst>(U)) {
        bool lhs = IC->getOperand(0) == V;
        bool uns = false;
        const char *op = predName(lhs ? IC->getPredicate() : swapPred(IC->getPredicate()), uns);
        if (!op)
          continue;
        Test t;
        t.op = op;
        t.uns = uns;
        t.rhs = E.eval(IC->getOperand(lhs ? 1 : 0), nullptr, E.B.guardDepth);
        t.site = E.siteOf(IC);
        t.viaPhi = viaPhi;
        tests.push_back(std::move(t));
      } else if (isa<CastInst>(U) || isa<FreezeInst>(U)) {
        push(U, viaPhi);
      } else if (isa<PHINode>(U)) {
        push(U, true);
      } else if (const auto *SW = dyn_cast<SwitchInst>(U)) {
        if (SW->getCondition() != V)
          continue;
        int n = 0;
        for (const auto &C : SW->cases()) {
          if (++n > E.B.maxAlts)
            break;
          Test t;
          t.op = "eq";
          t.rhs = E.intAV(C.getCaseValue()->getValue());
          t.site = E.siteOf(SW);
          t.viaPhi = viaPhi;
          tests.push_back(std::move(t));
        }
      } else if (const auto *BI = dyn_cast<BranchInst>(U)) {
        if (!BI->isConditional() || BI->getCondition() != V)
          continue;
        Test t;
        t.op = "ne";
        t.rhs = E.intAV(0, 1);
        t.site = E.siteOf(BI);
        t.viaPhi = viaPhi;
        tests.push_back(std::move(t));
      } else if (isa<ReturnInst>(U)) {
        returned = true;
      } else if (const auto *SI = dyn_cast<StoreInst>(U)) {
        if (SI->getValueOperand() != V)
          continue;
        // Kept in memory: follow the reads of the same location in this function.
        std::set<std::string> keys;
        for (PV &p : E.evalPtr(SI->getPointerOperand(), nullptr, E.B.guardDepth))
          if (p.isAddr && p.a.base->kind != PBase::Opaque)
            keys.insert(E.addrKey(p.a));
        if (keys.empty())
          continue;
        for (const Instruction &I : instructions(*F)) {
          const auto *LI = dyn_cast<LoadInst>(&I);
          if (!LI)
            continue;
          for (PV &p : E.evalPtr(LI->getPointerOperand(), nullptr, E.B.guardDepth))
            if (p.isAddr && keys.count(E.addrKey(p.a))) {
              push(LI, true);
              break;
            }
        }
      }
    }
  }
}

// ---------------------------------------------------------------- guards

namespace {
struct Guard {
  AVp lhs, rhs;
  std::string op;
  bool uns = false;
  bool taken = false;
  Site site;
  unsigned bits = 0;     // width of the compared values
  char lext = 0, rext = 0; // 'z' or 's': the operand is a zero or sign extension of a narrower value
  bool isSwitch = false;
  std::string lvar, rvar; // the operand is this index variable (Step::vid)
  bool gap = false;       // stores: a branch between two dominators of the store, not a dominating edge
};

unsigned widthOf(const Engine &E, const Value *V) {
  Type *t = V->getType();
  if (t->isIntegerTy())
    return t->getIntegerBitWidth();
  if (t->isPointerTy())
    return E.DL.getPointerSizeInBits();
  return 0;
}

char extOf(const Value *V) {
  if (isa<ZExtInst>(V))
    return 'z';
  if (isa<SExtInst>(V))
    return 's';
  return 0;
}
} // namespace

static void condGuard(Engine &E, const Value *C, bool taken, const Instruction *at,
                      std::vector<Guard> &out) {
  // not(x) is written as xor x, true
  while (true) {
    const auto *BO = dyn_cast<BinaryOperator>(C);
    if (!BO || BO->getOpcode() != Instruction::Xor)
      break;
    const auto *K = dyn_cast<ConstantInt>(BO->getOperand(1));
    if (!K || !K->isOne() || !BO->getType()->isIntegerTy(1))
      break;
    C = BO->getOperand(0);
    taken = !taken;
  }
  Guard g;
  g.taken = taken;
  g.site = E.siteOf(at);
  if (const auto *IC = dyn_cast<ICmpInst>(C)) {
    const char *op = predName(IC->getPredicate(), g.uns);
    if (!op)
      return;
    g.op = op;
    g.lhs = E.eval(IC->getOperand(0), nullptr, E.B.guardDepth);
    g.rhs = E.eval(IC->getOperand(1), nullptr, E.B.guardDepth);
    g.bits = widthOf(E, IC->getOperand(0));
    g.lext = extOf(IC->getOperand(0));
    g.rext = extOf(IC->getOperand(1));
    if (IC->getOperand(0)->getType()->isIntegerTy()) {
      g.lvar = E.indexVar(IC->getOperand(0)).vid;
      g.rvar = E.indexVar(IC->getOperand(1)).vid;
    }
  } else {
    g.op = "ne";
    g.lhs = E.eval(C, nullptr, E.B.guardDepth);
    g.rhs = E.intAV(0, 1);
    g.bits = widthOf(E, C);
    g.lext = extOf(C);
  }
  out.push_back(std::move(g));
}

static void guardsFor(Engine &E, const Instruction *At, DominatorTree &DT, std::vector<Guard> &out) {
  const BasicBlock *B0 = At->getParent();
  std::vector<const BasicBlock *> doms;
  for (auto *N = DT.getNode(B0); N; N = N->getIDom())
    doms.push_back(N->getBlock());
  for (auto it = doms.rbegin(); it != doms.rend(); ++it) {
    const BasicBlock *D = *it;
    if (D == B0)
      continue;
    const Instruction *T = D->getTerminator();
    if (const auto *BI = dyn_cast<BranchInst>(T)) {
      if (!BI->isConditional() || BI->getSuccessor(0) == BI->getSuccessor(1))
        continue;
      bool t = DT.dominates(BasicBlockEdge(D, BI->getSuccessor(0)), B0);
      bool f = DT.dominates(BasicBlockEdge(D, BI->getSuccessor(1)), B0);
      if (t == f)
        continue;
      condGuard(E, BI->getCondition(), t, BI, out);
    } else if (const auto *SW = dyn_cast<SwitchInst>(T)) {
      // The successor through which the site is reached, if there is one.
      const BasicBlock *via = nullptr;
      for (const BasicBlock *S : successors(D)) {
        if (S->getUniquePredecessor() == D && DT.dominates(S, B0)) {
          via = S;
          break;
        }
      }
      if (!via)
        continue;
      bool isDefault = SW->getDefaultDest() == via;
      std::vector<AVp> vals;
      bool more = false;
      for (const auto &C : SW->cases()) {
        bool toVia = C.getCaseSuccessor() == via;
        if (isDefault ? toVia : !toVia)
          continue;
        if ((int)vals.size() >= E.B.maxAlts) {
          more = true;
          break;
        }
        vals.push_back(E.intAV(C.getCaseValue()->getValue()));
      }
      if (vals.empty())
        continue;
      if (more)
        vals.push_back(E.unknownAV("more alternatives than max_alts", Engine::kMaxAlts));
      Guard g;
      g.op = "eq";
      g.taken = !isDefault;
      g.site = E.siteOf(SW);
      g.lhs = E.eval(SW->getCondition(), nullptr, E.B.guardDepth);
      g.rhs = E.mkPhi(std::move(vals));
      g.bits = widthOf(E, SW->getCondition());
      g.lext = extOf(SW->getCondition());
      g.isSwitch = true;
      out.push_back(std::move(g));
    }
  }
}

static void putGuards(Engine &E, std::string &o, const std::vector<Guard> &guards) {
  o += "[";
  for (size_t i = 0; i < guards.size(); ++i) {
    if (i)
      o += ",";
    o += "{\"lhs\":";
    E.putAV(o, *guards[i].lhs);
    o += ",\"op\":";
    jsonStr(o, guards[i].op);
    o += ",\"rhs\":";
    E.putAV(o, *guards[i].rhs);
    o += guards[i].taken ? ",\"taken\":true" : ",\"taken\":false";
    o += ",\"site\":";
    E.putSite(o, guards[i].site);
    if (guards[i].uns)
      o += ",\"unsigned\":true";
    if (guards[i].bits)
      o += ",\"bits\":" + std::to_string(guards[i].bits);
    if (guards[i].lext)
      o += std::string(",\"lext\":\"") + guards[i].lext + "\"";
    if (guards[i].rext)
      o += std::string(",\"rext\":\"") + guards[i].rext + "\"";
    if (guards[i].isSwitch)
      o += ",\"switch\":true";
    if (E.renderVars && !guards[i].lvar.empty()) {
      o += ",\"lvar\":";
      jsonStr(o, guards[i].lvar);
    }
    if (E.renderVars && !guards[i].rvar.empty()) {
      o += ",\"rvar\":";
      jsonStr(o, guards[i].rvar);
    }
    if (guards[i].gap)
      o += ",\"gap\":true";
    o += "}";
  }
  o += "]";
}

// Does the store run in every pass through its function (in every iteration of
// its loops) in which its guards hold? `gaps` receives the branches that lie
// between two dominators of the store without being a dominating edge (an early
// return on an API result, for example): the answer is yes only if they all let
// the store through. Calls are taken to return.
static bool storeSure(Engine &E, const Instruction *S, DominatorTree &DT, PostDominatorTree &PDT,
                      LoopInfo &LI, std::vector<Guard> &gaps) {
  const BasicBlock *B = S->getParent();
  if (!DT.getNode(B))
    return false;
  // every loop around the store leaves through its header only (no break, no return inside)
  for (const Loop *L = LI.getLoopFor(B); L; L = L->getParentLoop()) {
    SmallVector<BasicBlock *, 4> ex;
    L->getExitingBlocks(ex);
    if (ex.size() != 1 || ex[0] != L->getHeader())
      return false;
  }
  std::vector<const BasicBlock *> chain;
  for (auto *N = DT.getNode(B); N; N = N->getIDom())
    chain.push_back(N->getBlock());
  std::reverse(chain.begin(), chain.end());
  const unsigned kMaxGap = 16;
  for (size_t m = 0; m + 1 < chain.size(); ++m) {
    const BasicBlock *X = chain[m], *Y = chain[m + 1];
    if (PDT.dominates(Y, X))
      continue;
    const BasicBlock *from = X;
    if (const auto *BI = dyn_cast<BranchInst>(X->getTerminator())) {
      if (BI->isConditional() && BI->getSuccessor(0) != BI->getSuccessor(1)) {
        bool t = DT.dominates(BasicBlockEdge(X, BI->getSuccessor(0)), B);
        bool f = DT.dominates(BasicBlockEdge(X, BI->getSuccessor(1)), B);
        if (t != f) {
          const BasicBlock *Sx = BI->getSuccessor(t ? 0 : 1);
          if (Sx == Y || PDT.dominates(Y, Sx))
            continue;
          from = Sx;
        }
      }
    }
    // The region between `from` and Y: its branches are the gap conditions.
    if (LI.getLoopFor(Y) != LI.getLoopFor(X))
      return false;
    std::vector<const BasicBlock *> work{from};
    std::set<const BasicBlock *> seen{from};
    while (!work.empty()) {
      const BasicBlock *R = work.back();
      work.pop_back();
      if (R == Y)
        continue;
      if (seen.size() > kMaxGap || LI.getLoopFor(R) != LI.getLoopFor(X))
        return false;
      const Instruction *T = R->getTerminator();
      if (R != X || from == X) {
        const auto *BI = dyn_cast<BranchInst>(T);
        if (BI && BI->isConditional()) {
          size_t before = gaps.size();
          condGuard(E, BI->getCondition(), true, BI, gaps);
          if (gaps.size() == before)
            return false;
          gaps.back().gap = true;
        } else if (!BI && !isa<ReturnInst>(T) && !isa<UnreachableInst>(T)) {
          return false;
        }
      }
      for (const BasicBlock *N : successors(R))
        if (seen.insert(N).second)
          work.push_back(N);
    }
  }
  return true;
}

static void putCallGuards(Engine &E, const CallBase *CB, DominatorTree &DT, std::string &o) {
  std::vector<Guard> guards;
  guardsFor(E, CB, DT, guards);
  if (guards.empty())
    return;
  o += ",\"guards\":";
  E.collectStores = true;
  putGuards(E, o, guards);
  E.collectStores = false;
}

void Engine::emitStores(std::string &o) {
  o += "\"stores\":[";
  KindScope ks(*this, 1);
  // The guards of these stores are rendered without collecting further stores.
  for (size_t i = 0; i < storeList.size(); ++i) {
    const Instruction *S = storeList[i];
    Function &F = const_cast<Function &>(*S->getFunction());
    DominatorTree DT(F);
    PostDominatorTree PDT(F);
    LoopInfo LI(DT);
    std::vector<Guard> guards, gaps;
    guardsFor(*this, S, DT, guards);
    bool sure = storeSure(*this, S, DT, PDT, LI, gaps);
    if (sure)
      for (Guard &g : gaps)
        guards.push_back(std::move(g));
    o += i ? ",\n" : "\n";
    o += "{\"sid\":" + std::to_string(i) + ",\"in\":";
    jsonStr(o, F.getName());
    o += ",\"site\":";
    putSite(o, siteOf(S));
    o += sure ? ",\"sure\":true" : ",\"sure\":false";
    o += ",\"guards\":";
    putGuards(*this, o, guards);
    o += "}";
  }
  o += "\n]";
}

// ---------------------------------------------------------------- API calls

// Parameter leaves of a value tree, including location bases, writers and
// format arguments.
void Engine::paramLeaves(const AV &a, std::set<std::pair<std::string, unsigned>> &out) {
  if (a.k == AV::Param)
    out.insert({a.s, a.index});
  for (const AVp &k : a.kids)
    paramLeaves(*k, out);
  if (a.baseAV)
    paramLeaves(*a.baseAV, out);
  for (const Src &s : a.from) {
    if (s.value)
      paramLeaves(*s.value, out);
    for (const AVp &x : s.args)
      paramLeaves(*x, out);
  }
}

void Engine::emitApiCalls(std::string &o) {
  o += "\"api_calls\":[";
  bool first = true;
  const Function *curF = nullptr;
  std::unique_ptr<DominatorTree> DT;
  std::unique_ptr<LoopInfo> LI;
  for (unsigned cIdx = 0; cIdx < apiCalls.size(); ++cIdx) {
    const CallBase *CB = apiCalls[cIdx];
    const Function *F = CB->getFunction();
    if (F != curF) {
      curF = F;
      DT = std::make_unique<DominatorTree>(const_cast<Function &>(*F));
      LI = std::make_unique<LoopInfo>(*DT);
    }
    const Function *G = calleeOf(CB);
    const ApiSpec &spec = apis[G->getName().str()];
    o += first ? "\n" : ",\n";
    first = false;
    o += "{\"id\":";
    jsonStr(o, apiId[CB]);
    o += ",\"api\":";
    jsonStr(o, G->getName());
    o += ",\"caller\":";
    jsonStr(o, F->getName());
    o += ",\"site\":";
    putSite(o, siteOf(CB));
    o += ",\"args\":[";
    {
      KindScope ks(*this, 0);
      bool f2 = true;
      for (unsigned aIdx = 0; aIdx < spec.args.size(); ++aIdx) {
        const ApiArg &a = spec.args[aIdx];
        if (!f2)
          o += ",";
        f2 = false;
        AVp v;
        if (a.index < CB->arg_size()) {
          const Value *arg = CB->getArgOperand(a.index);
          v = eval(arg, nullptr, B.maxDepth);
          // A key pointer names a string or buffer: add the writers of the
          // bytes, unless the pointer itself is the key (via: location).
          if (a.role == "key" && a.via != "location" && arg->getType()->isPointerTy())
            v = withPointee(v, nullptr, B.maxDepth - 1);
        } else {
          v = unknownAV("missing argument");
        }
        // Parameters still present in the value (also inside writers and
        // format arguments) flow into this argument.
        std::set<std::pair<std::string, unsigned>> leaves;
        paramLeaves(*v, leaves);
        for (const auto &pl : leaves)
          if (const Function *PF = M.getFunction(pl.first))
            if (pl.second < PF->arg_size())
              avFlows.push_back({PF->getArg(pl.second), cIdx, aIdx});
        o += "{\"index\":" + std::to_string(a.index) + ",\"role\":";
        jsonStr(o, a.role);
        o += ",\"value\":";
        std::map<std::string, uint64_t> before = cutCount;
        putAV(o, *v);
        ++argCount;
        for (auto &kv : cutCount)
          if (kv.second != before[kv.first])
            ++argsWithCut[kv.first];
        o += "}";
      }
    }
    o += "]";
    {
      KindScope ks(*this, 1);
      std::vector<Test> tests;
      bool returned = false;
      resultTests(*this, CB, tests, returned);
      o += ",\"result\":{\"used\":";
      o += CB->use_empty() ? "false" : "true";
      o += ",\"tests\":[";
      for (size_t i = 0; i < tests.size(); ++i) {
        if (i)
          o += ",";
        o += "{\"op\":";
        jsonStr(o, tests[i].op);
        o += ",\"rhs\":";
        putAV(o, *tests[i].rhs);
        o += ",\"site\":";
        putSite(o, tests[i].site);
        if (tests[i].uns)
          o += ",\"unsigned\":true";
        if (tests[i].viaPhi)
          o += ",\"phi\":true";
        o += "}";
      }
      o += "],\"returned\":";
      o += returned ? "true" : "false";
      o += "}";

      std::vector<Guard> guards;
      guardsFor(*this, CB, *DT, guards);
      o += ",\"guards\":";
      collectStores = true;
      putGuards(*this, o, guards);
      collectStores = false;
    }
    o += ",\"in_loop\":";
    o += LI->getLoopFor(CB->getParent()) ? "true" : "false";
    putLoops(*this, CB, *LI, o);
    o += "}";
  }
  o += "\n]";
}

// ---------------------------------------------------------------- parameter flows

// Parameters of the enclosing function that an SSA value is computed from.
static void paramDeps(const Engine &E, const Value *V, std::set<const Argument *> &out,
                      std::set<const Value *> &seen) {
  if (!seen.insert(V).second)
    return;
  if (const auto *A = dyn_cast<Argument>(V)) {
    out.insert(A);
    return;
  }
  if (const auto *G = dyn_cast<GEPOperator>(V)) {
    paramDeps(E, G->getPointerOperand(), out, seen);
    return;
  }
  const auto *U = dyn_cast<User>(V);
  if (!U || isa<GlobalValue>(V))
    return;
  if (const auto *I = dyn_cast<Instruction>(V)) {
    switch (I->getOpcode()) {
    case Instruction::PHI:
      for (const Use &u : cast<PHINode>(I)->incoming_values())
        paramDeps(E, u.get(), out, seen);
      return;
    case Instruction::Select:
      paramDeps(E, I->getOperand(1), out, seen);
      paramDeps(E, I->getOperand(2), out, seen);
      return;
    case Instruction::Load:
      paramDeps(E, cast<LoadInst>(I)->getPointerOperand(), out, seen);
      return;
    case Instruction::Call:
    case Instruction::Invoke: {
      const auto *CB = cast<CallBase>(I);
      const Function *G = calleeOf(CB);
      if (!G || G->isDeclaration() || E.apis.count(G->getName().str()))
        return;
      for (const Use &u : CB->args())
        paramDeps(E, u.get(), out, seen);
      return;
    }
    default:
      if (isa<CastInst>(I) || isa<BinaryOperator>(I) || isa<FreezeInst>(I))
        for (const Use &u : I->operands())
          paramDeps(E, u.get(), out, seen);
      return;
    }
  }
  if (const auto *CE = dyn_cast<ConstantExpr>(V))
    if (CE->isCast())
      paramDeps(E, CE->getOperand(0), out, seen);
}

void Engine::emitParamFlows(std::string &o) {
  // (function, parameter) -> set of (API call ordinal, spec argument ordinal)
  using Target = std::pair<unsigned, unsigned>;
  std::map<std::pair<const Function *, unsigned>, std::set<Target>> flows;
  std::vector<std::pair<const Function *, unsigned>> work;
  auto add = [&](const Argument *A, Target t) {
    auto key = std::make_pair(A->getParent(), A->getArgNo());
    if (flows[key].insert(t).second)
      work.push_back(key);
  };
  for (const AvFlow &f : avFlows)
    add(f.param, {f.call, f.arg});
  for (unsigned c = 0; c < apiCalls.size(); ++c) {
    const CallBase *CB = apiCalls[c];
    const ApiSpec &spec = apis[calleeOf(CB)->getName().str()];
    for (unsigned a = 0; a < spec.args.size(); ++a) {
      if (spec.args[a].index >= CB->arg_size())
        continue;
      std::set<const Argument *> deps;
      std::set<const Value *> seen;
      paramDeps(*this, CB->getArgOperand(spec.args[a].index), deps, seen);
      for (const Argument *A : deps)
        add(A, {c, a});
    }
  }
  while (!work.empty()) {
    auto key = work.back();
    work.pop_back();
    auto cs = callSites.find(key.first);
    if (cs == callSites.end())
      continue;
    std::set<Target> targets = flows[key];
    for (const CallBase *CB : cs->second) {
      if (key.second >= CB->arg_size())
        continue;
      std::set<const Argument *> deps;
      std::set<const Value *> seen;
      paramDeps(*this, CB->getArgOperand(key.second), deps, seen);
      for (const Argument *A : deps)
        for (const Target &t : targets)
          add(A, t);
    }
  }
  o += "\"param_flows\":[";
  bool first = true;
  for (const Function &F : M) {
    if (F.isDeclaration())
      continue;
    for (unsigned i = 0; i < F.arg_size(); ++i) {
      auto it = flows.find({&F, i});
      if (it == flows.end())
        continue;
      for (const Target &t : it->second) {
        const CallBase *CB = apiCalls[t.first];
        const ApiArg &a = apis[calleeOf(CB)->getName().str()].args[t.second];
        o += first ? "\n" : ",\n";
        first = false;
        o += "{\"func\":";
        jsonStr(o, F.getName());
        o += ",\"param\":" + std::to_string(i) + ",\"to_api_call\":";
        jsonStr(o, apiId[CB]);
        o += ",\"to_arg\":" + std::to_string(a.index) + ",\"role\":";
        jsonStr(o, a.role);
        o += "}";
      }
    }
  }
  o += "\n]";
}

// ---------------------------------------------------------------- globals

// True when an initializer holds a pointer to a function or to another global
// (a string, an object), at any depth.
static bool holdsPointer(const Constant *C, int depth = 0) {
  if (depth > 16 || C->isNullValue())
    return false;
  if (C->getType()->isPointerTy())
    return isa<GlobalValue>(C->stripPointerCasts()) || isa<ConstantExpr>(C);
  if (isa<ConstantData>(C))
    return false; // integers, floats, packed strings of bytes
  for (const Use &U : C->operands())
    if (const auto *K = dyn_cast<Constant>(U.get()))
      if (holdsPointer(K, depth + 1))
        return true;
  return false;
}

void Engine::emitGlobals(std::string &o) {
  std::map<const GlobalVariable *, std::string> done;
  const GlobalVariable *image = nullptr;
  // The table object is named by a string, so the initializer does not contain
  // an LLVM reference that would otherwise keep a zero-filled image.
  const GlobalVariable *fileDef = M.getNamedGlobal("CFE_TBL_FileDef");
  if (fileDef && fileDef->hasInitializer()) {
    if (const Constant *name = fileDef->getInitializer()->getAggregateElement(0u)) {
      AVp objectName = renderConst(name);
      if (objectName->k == AV::Str)
        image = M.getNamedGlobal(objectName->s);
    }
  }
  // Named by an emitted value or the file definition, or a non-private global whose initializer is
  // not all zero and is an aggregate (table images, object tables, strings)
  // or holds a function pointer or the address of a string or object.
  auto wanted = [&](const GlobalVariable &GV) {
    if (GV.getName().starts_with("llvm."))
      return false;
    if (globalsSeen.count(&GV) || (&GV == image && GV.hasInitializer()))
      return true;
    if (!GV.hasInitializer() || GV.hasPrivateLinkage())
      return false;
    const Constant *C = GV.getInitializer();
    if (C->isNullValue())
      return false;
    return GV.getValueType()->isAggregateType() || holdsPointer(C);
  };
  bool changed = true;
  while (changed) {
    changed = false;
    for (const GlobalVariable &GV : M.globals()) {
      if (done.count(&GV) || !wanted(GV))
        continue;
      std::string s = "{\"name\":";
      jsonStr(s, GV.getName());
      s += GV.isConstant() ? ",\"constant\":true" : ",\"constant\":false";
      s += ",\"linkage\":";
      jsonStr(s, linkageName(GV));
      if (GV.getValueType()->isSized())
        s += ",\"size\":" + std::to_string(DL.getTypeAllocSize(GV.getValueType()));
      s += ",\"init\":";
      if (GV.hasInitializer())
        putAV(s, *(&GV == image ? renderTableImage(&GV) : renderGlobalInit(&GV)));
      else
        s += "null";
      s += "}";
      done[&GV] = std::move(s);
      changed = true;
    }
  }
  o += "\"globals\":[";
  bool first = true;
  for (const GlobalVariable &GV : M.globals()) {
    auto it = done.find(&GV);
    if (it == done.end())
      continue;
    o += first ? "\n" : ",\n";
    first = false;
    o += it->second;
  }
  o += "\n]";
}

// ---------------------------------------------------------------- parameters

void Engine::emitParams(std::string &o, const std::vector<std::string> &passes) {
  o += "\"params\":{\"max_depth\":" + std::to_string(B.maxDepth);
  o += ",\"guard_depth\":" + std::to_string(B.guardDepth);
  o += ",\"max_alts\":" + std::to_string(B.maxAlts);
  o += ",\"max_nodes\":" + std::to_string(B.maxNodes);
  o += ",\"zero_run\":" + std::to_string(B.zeroRun);
  o += ",\"passes\":[";
  for (size_t i = 0; i < passes.size(); ++i) {
    if (i)
      o += ",";
    jsonStr(o, passes[i]);
  }
  o += "]";
  auto counts = [&](const char *name, std::map<std::string, uint64_t> &m) {
    o += std::string(",\"") + name + "\":{";
    bool first = true;
    for (const std::string *b : {&kMaxDepth, &kGuardDepth, &kMaxAlts, &kMaxNodes}) {
      if (!first)
        o += ",";
      first = false;
      jsonStr(o, *b);
      o += ":" + std::to_string(m[*b]);
    }
    o += "}";
  };
  counts("bound_hits", cutCount);
  o += ",\"api_args\":" + std::to_string(argCount);
  counts("api_args_cut", argsWithCut);
  o += ",\"copy_offset_lost\":" + std::to_string(copyOffsetLost);
  o += ",\"deref_cells_generalised\":" + std::to_string(derefCellsGeneralised);
  o += ",\"indirect_target_rule\":";
  jsonStr(o, indirectRule);
  o += ",\"indirect_calls\":{\"sites\":" + std::to_string(ind.sites);
  o += ",\"indirect_sites_bound\":" + std::to_string(ind.bound);
  o += ",\"indirect_targets_unresolved\":" + std::to_string(ind.unresolved);
  o += ",\"unresolved_by_reason\":{\"value_not_a_function\":" + std::to_string(ind.notAFunction);
  o += ",\"callers_in_other_modules\":" + std::to_string(ind.outsideCallers);
  o += ",\"writers_of_unknown_extent\":" + std::to_string(ind.unknownExtent);
  o += ",\"own_argument_written_and_not_every_target_bound\":" + std::to_string(ind.selfNotBound);
  o += ",\"no_target_can_be_bound\":" + std::to_string(ind.noTargetBound) + "}";
  o += ",\"alternatives_set_aside\":" + std::to_string(ind.setAside);
  o += ",\"arity_mismatch\":" + std::to_string(ind.arity);
  o += ",\"address_escapes\":" + std::to_string(ind.escapes);
  o += ",\"reached_by_a_call_not_bound\":" + std::to_string(ind.unboundReach);
  o += ",\"targets_not_defined\":" + std::to_string(ind.declared);
  o += ",\"index_passes\":" + std::to_string(ind.passes);
  o += ",\"not_settled\":" + std::to_string(ind.notStable) + "}";
  o += "}";
}

} // namespace resdep
