// Pointer layer: which location does a pointer value designate.
// No memory contents are read here; a pointer that was itself loaded from
// memory becomes a Deref base and is resolved by the value layer.
#include "engine.h"

#include "llvm/Analysis/ConstantFolding.h"
#include "llvm/IR/Constants.h"
#include "llvm/IR/GlobalAlias.h"

using namespace llvm;

namespace resdep {

// ---------------------------------------------------------------- bases

PBaseP Engine::globalBase(const GlobalVariable *GV) {
  auto b = std::make_shared<PBase>();
  b->kind = PBase::Global;
  b->gv = GV;
  b->key = "@" + GV->getName().str();
  return b;
}

PBaseP Engine::localBase(const AllocaInst *AI) {
  auto b = std::make_shared<PBase>();
  b->kind = PBase::Local;
  b->ai = AI;
  auto it = locals.find(AI);
  b->text = it != locals.end() ? it->second.text
                               : "local:" + AI->getFunction()->getName().str() + ":?";
  b->key = b->text;
  return b;
}

PBaseP Engine::derefBase(const Addr &loc, const Instruction *LI) {
  auto b = std::make_shared<PBase>();
  b->kind = PBase::Deref;
  b->ptrLoc = std::make_shared<Addr>(loc);
  b->inst = LI;
  b->key = "*(" + addrKey(loc) + ")";
  return b;
}

PBaseP Engine::paramBase(const Function *F, unsigned idx, const std::string &cut) {
  auto b = std::make_shared<PBase>();
  b->kind = PBase::Param;
  b->fn = F;
  b->idx = idx;
  b->cut = cut;
  b->key = "param:" + F->getName().str() + ":" + std::to_string(idx);
  return b;
}

PBaseP Engine::retBase(const CallBase *CB, const std::string &cut) {
  auto b = std::make_shared<PBase>();
  b->kind = PBase::Ret;
  b->inst = CB;
  b->cut = cut;
  auto it = instOrd.find(CB);
  b->key = "ret:" + CB->getFunction()->getName().str() + "#" +
           std::to_string(it != instOrd.end() ? it->second : 0);
  return b;
}

PBaseP Engine::opaqueBase(const std::string &why) {
  auto b = std::make_shared<PBase>();
  b->kind = PBase::Opaque;
  b->text = why;
  b->key = "opaque#" + std::to_string(++opaqueSeq_);
  return b;
}

// ---------------------------------------------------------------- paths

std::vector<Step> Engine::canonPath(const std::vector<Step> &p) {
  size_t n = p.size();
  while (n > 0 && p[n - 1].kind != Step::Any && p[n - 1].delta == 0)
    --n;
  return std::vector<Step>(p.begin(), p.begin() + n);
}

bool Engine::constPath(const Addr &A) {
  for (const Step &s : A.path)
    if (s.kind == Step::Any)
      return false;
  return true;
}

int64_t Engine::pathOff(const Addr &A) {
  int64_t o = 0;
  for (const Step &s : A.path)
    o += s.delta;
  return o;
}

std::string Engine::addrKey(const Addr &A) const {
  std::string k = A.base->key;
  for (const Step &s : canonPath(A.path)) {
    switch (s.kind) {
    case Step::Field:
      k += ".f" + std::to_string(s.n);
      break;
    case Step::Index:
      k += "[" + std::to_string(s.n) + "]";
      break;
    case Step::Any:
      k += "[*]";
      break;
    case Step::Offset:
      k += "+" + std::to_string(s.n);
      break;
    }
  }
  return k;
}

bool Engine::addrHasParamOf(const Addr &A, const Function *F) const {
  const PBase *b = A.base.get();
  while (b) {
    if (b->kind == PBase::Param)
      return b->fn == F;
    if (b->kind != PBase::Deref)
      return false;
    b = b->ptrLoc->base.get();
  }
  return false;
}

bool Engine::pvsHaveParamOf(const PVs &pvs, const Function *F) const {
  for (const PV &p : pvs) {
    if (p.isAddr) {
      if (addrHasParamOf(p.a, F))
        return true;
    } else if (p.other) {
      for (const Function *G : p.other->pf)
        if (G == F)
          return true;
    }
  }
  return false;
}

static Step fieldStep(unsigned k, int64_t off) {
  Step s;
  s.kind = Step::Field;
  s.n = k;
  s.delta = off;
  return s;
}

static Step indexStep(int64_t n, int64_t stride, uint64_t count) {
  Step s;
  s.kind = Step::Index;
  s.n = n;
  s.delta = n * stride;
  s.stride = stride;
  s.count = count;
  return s;
}

static Step anyStep(int64_t stride, uint64_t count) {
  Step s;
  s.kind = Step::Any;
  s.stride = stride;
  s.count = count;
  return s;
}

// Walk down from A.curTy by c bytes (0 < c < size of curTy).
static void descend(const DataLayout &DL, Addr &A, int64_t c) {
  Type *t = A.curTy;
  while (c != 0 && t) {
    if (auto *ST = dyn_cast<StructType>(t)) {
      if (ST->isOpaque() || ST->getNumElements() == 0)
        break;
      const StructLayout *SL = DL.getStructLayout(ST);
      unsigned k = SL->getElementContainingOffset(c);
      int64_t fo = SL->getElementOffset(k);
      A.path.push_back(fieldStep(k, fo));
      c -= fo;
      t = ST->getElementType(k);
    } else if (auto *AT = dyn_cast<ArrayType>(t)) {
      int64_t es = DL.getTypeAllocSize(AT->getElementType());
      if (es == 0)
        break;
      int64_t k = c / es;
      A.path.push_back(indexStep(k, es, AT->getNumElements()));
      c -= k * es;
      t = AT->getElementType();
    } else {
      break;
    }
  }
  if (c != 0) {
    Step s;
    s.kind = Step::Offset;
    s.n = c;
    s.delta = c;
    A.path.push_back(s);
    t = nullptr;
  }
  A.curTy = t;
}

bool Engine::addOffset(Addr &A, int64_t c) {
  if (c == 0)
    return true;
  if (!A.curTy || !A.curTy->isSized()) {
    if (!A.path.empty() && A.path.back().kind == Step::Offset) {
      Step &L = A.path.back();
      L.n += c;
      L.delta += c;
      if (L.n == 0)
        A.path.pop_back();
    } else {
      Step s;
      s.kind = Step::Offset;
      s.n = c;
      s.delta = c;
      A.path.push_back(s);
    }
    return true;
  }
  int64_t sz = DL.getTypeAllocSize(A.curTy);
  if (c > 0 && c < sz) {
    descend(DL, A, c);
    return true;
  }
  // Outside the designated object: redo the path from the root object.
  if (constPath(A) && (A.base->kind == PBase::Global || A.base->kind == PBase::Local)) {
    Type *root = A.base->kind == PBase::Global ? A.base->gv->getValueType()
                                               : A.base->ai->getAllocatedType();
    int64_t total = pathOff(A) + c;
    if (root->isSized() && total >= 0 && total < (int64_t)DL.getTypeAllocSize(root)) {
      A.path.clear();
      A.curTy = root;
      if (total)
        descend(DL, A, total);
      return true;
    }
  }
  if (!A.path.empty()) {
    Step &L = A.path.back();
    if (L.kind == Step::Index && L.stride > 0 && c % L.stride == 0 && sz == L.stride) {
      L.n += c / L.stride;
      L.delta += c;
      return true;
    }
  }
  return false;
}

// Zero-offset walk from A.curTy to `target`; restores the path on failure.
static bool descendZeroTo(const DataLayout &DL, Addr &A, Type *target) {
  std::vector<Step> saved = A.path;
  Type *t = A.curTy;
  for (int i = 0; i < 32 && t; ++i) {
    if (t == target) {
      A.curTy = t;
      return true;
    }
    if (auto *ST = dyn_cast<StructType>(t)) {
      if (ST->isOpaque() || ST->getNumElements() == 0)
        break;
      A.path.push_back(fieldStep(0, 0));
      t = ST->getElementType(0);
    } else if (auto *AT = dyn_cast<ArrayType>(t)) {
      A.path.push_back(
          indexStep(0, DL.getTypeAllocSize(AT->getElementType()), AT->getNumElements()));
      t = AT->getElementType();
    } else {
      break;
    }
  }
  A.path = saved;
  return false;
}

// Pointer arithmetic by whole elements of size `stride`.
// Returns 0: not understood, 1: an element was selected, 2: a byte offset was added.
static int ptrIndex(Engine &E, Addr &A, int64_t stride, const ConstantInt *C0) {
  const DataLayout &DL = E.DL;
  int64_t c = C0 ? C0->getSExtValue() : 0;
  // (a) another element of the array the last step already indexes
  if (!A.path.empty()) {
    Step &L = A.path.back();
    if ((L.kind == Step::Index || L.kind == Step::Any) && L.stride == stride && stride > 0) {
      if (C0 && L.kind == Step::Index) {
        L.n += c;
        L.delta += c * stride;
      } else {
        L.kind = Step::Any;
        L.n = 0;
        L.delta = 0;
      }
      return 1;
    }
  }
  // (b) the designated object is, or starts with, an array of such elements
  if (A.curTy && stride > 0) {
    std::vector<Step> saved = A.path;
    Type *t = A.curTy;
    for (int i = 0; i < 32 && t; ++i) {
      if (auto *AT = dyn_cast<ArrayType>(t)) {
        int64_t es = DL.getTypeAllocSize(AT->getElementType());
        if (es == stride) {
          A.path.push_back(C0 ? indexStep(c, es, AT->getNumElements())
                              : anyStep(es, AT->getNumElements()));
          A.curTy = AT->getElementType();
          return 1;
        }
        A.path.push_back(indexStep(0, es, AT->getNumElements()));
        t = AT->getElementType();
      } else if (auto *ST = dyn_cast<StructType>(t)) {
        if (ST->isOpaque() || ST->getNumElements() == 0)
          break;
        A.path.push_back(fieldStep(0, 0));
        t = ST->getElementType(0);
      } else {
        break;
      }
    }
    A.path = saved;
  }
  // (c) a plain pointer value: element of the sequence it points into
  bool ptrBase = A.base->kind != PBase::Global && A.base->kind != PBase::Local;
  if (ptrBase && A.path.empty() && stride > 0) {
    A.path.push_back(C0 ? indexStep(c, stride, 0) : anyStep(stride, 0));
    return 1;
  }
  // (d) constant distance in bytes
  if (C0 && E.addOffset(A, c * stride))
    return 2;
  return 0;
}

bool Engine::applyGEP(Addr &A, const GEPOperator *G) {
  Type *srcTy = G->getSourceElementType();
  if (!srcTy->isSized())
    return false;
  auto idx = G->idx_begin();
  if (idx == G->idx_end())
    return true;
  const auto *C0 = dyn_cast<ConstantInt>(idx->get());
  bool more = G->getNumIndices() > 1;
  if (!(C0 && C0->isZero())) {
    int r = ptrIndex(*this, A, DL.getTypeAllocSize(srcTy), C0);
    if (r == 0)
      return false;
    if (r == 1 || more)
      A.curTy = srcTy;
  } else if (A.curTy != srcTy) {
    // The GEP looks at the object as srcTy. Declared types come from the
    // GEP, so when the views cannot be reconciled the GEP's view is taken.
    if (!A.curTy || !descendZeroTo(DL, A, srcTy))
      A.curTy = srcTy;
  }
  ++idx;
  Type *t = A.curTy;
  if (more)
    t = srcTy;
  for (; idx != G->idx_end(); ++idx) {
    const auto *CI = dyn_cast<ConstantInt>(idx->get());
    if (auto *ST = dyn_cast<StructType>(t)) {
      if (!CI)
        return false;
      unsigned k = CI->getZExtValue();
      if (k >= ST->getNumElements())
        return false;
      A.path.push_back(fieldStep(k, DL.getStructLayout(ST)->getElementOffset(k)));
      t = ST->getElementType(k);
    } else if (auto *AT = dyn_cast<ArrayType>(t)) {
      int64_t es = DL.getTypeAllocSize(AT->getElementType());
      A.path.push_back(CI ? indexStep(CI->getSExtValue(), es, AT->getNumElements())
                          : anyStep(es, AT->getNumElements()));
      t = AT->getElementType();
    } else {
      return false;
    }
  }
  A.curTy = t;
  return true;
}

// ---------------------------------------------------------------- evaluation

static PV addrPV(PBaseP b, Type *ty) {
  PV p;
  p.isAddr = true;
  p.a.base = std::move(b);
  p.a.curTy = ty;
  return p;
}

static PV otherPV(AVp a) {
  PV p;
  p.other = std::move(a);
  return p;
}

void Engine::limitPVs(PVs &pvs) {
  std::set<std::string> seen;
  PVs out;
  for (PV &p : pvs) {
    std::string k = p.isAddr ? "A" + addrKey(p.a) : "O" + avKey(p.other);
    if (seen.insert(k).second)
      out.push_back(std::move(p));
  }
  if ((int)out.size() > B.maxAlts) {
    out.resize(B.maxAlts);
    out.push_back(otherPV(unknownAV("more alternatives than max_alts", kMaxAlts)));
  }
  pvs = std::move(out);
}

Frame *Engine::keepFrame(const Function *F) {
  auto &p = keepFrames_[F];
  if (!p) {
    p = std::make_unique<Frame>();
    p->F = F;
    p->keep = true;
  }
  return p.get();
}

static Frame *frameFor(const Value *V, Frame *fr) {
  if (!fr)
    return nullptr;
  if (auto *I = dyn_cast<Instruction>(V))
    return fr->F == I->getFunction() ? fr : nullptr;
  if (auto *A = dyn_cast<Argument>(V))
    return fr->F == A->getParent() ? fr : nullptr;
  return nullptr;
}

PVs Engine::evalPtr(const Value *V, Frame *fr, int rem) {
  fr = frameFor(V, fr);
  MemoKey mk(V, memoTag(rem));
  auto &memo = fr ? fr->memoPV : memoPV_;
  auto it = memo.find(mk);
  if (it != memo.end())
    return it->second;
  auto ip = std::make_pair(V, fr);
  if (!inProgPV_.insert(ip).second) {
    ++cycleCuts_;
    return {};
  }
  uint64_t before = cycleCuts_;
  PVs r = computePtr(V, fr, rem);
  limitPVs(r);
  inProgPV_.erase(ip);
  if (cycleCuts_ == before || (inProgPV_.empty() && inProgAV_.empty() && inProgLoad_.empty()))
    memo[mk] = r;
  return r;
}

PVs Engine::paramPtr(const Argument *A, Frame *fr, int rem) {
  const Function *F = A->getParent();
  unsigned idx = A->getArgNo();
  if (fr) {
    if (fr->keep)
      return {addrPV(paramBase(F, idx), nullptr)};
    auto it = fr->pv.find(idx);
    if (it != fr->pv.end())
      return it->second;
    PVs r;
    if (idx < fr->call->arg_size())
      r = evalPtr(fr->call->getArgOperand(idx), fr->parent, fr->rem);
    fr->pv[idx] = r;
    return r;
  }
  PVs out;
  auto cs = callSites.find(F);
  bool hasSites = cs != callSites.end() && !cs->second.empty();
  if (hasSites) {
    if (rem <= 0)
      return {addrPV(paramBase(F, idx, boundName()), nullptr)};
    auto key = std::make_pair(F, idx);
    if (!inProgParam_.insert(key).second) {
      ++cycleCuts_;
      return {};
    }
    for (const CallBase *CB : cs->second) {
      if (idx >= CB->arg_size())
        continue;
      PVs r = evalPtr(CB->getArgOperand(idx), nullptr, rem - 1);
      out.insert(out.end(), r.begin(), r.end());
    }
    inProgParam_.erase(key);
  }
  if (!hasSites || open.count(F))
    out.push_back(addrPV(paramBase(F, idx), nullptr));
  return out;
}

static const Function *calleeOf(const CallBase *CB) {
  return dyn_cast<Function>(CB->getCalledOperand()->stripPointerCasts());
}

PVs Engine::callPtr(const CallBase *CB, Frame *fr, int rem) {
  const Function *G = calleeOf(CB);
  if (!G)
    return {addrPV(opaqueBase("indirect call"), nullptr)};
  if (G->isDeclaration() || apis.count(G->getName().str()))
    return {addrPV(retBase(CB), nullptr)};
  if (rem <= 0)
    return {addrPV(retBase(CB, boundName()), nullptr)};
  if (!foldStack_.insert(G).second)
    return {addrPV(retBase(CB), nullptr)};
  std::vector<const Value *> rets;
  for (const BasicBlock &BB : *G)
    if (auto *RI = dyn_cast<ReturnInst>(BB.getTerminator()))
      if (RI->getReturnValue())
        rets.push_back(RI->getReturnValue());
  PVs out;
  Frame *kf = keepFrame(G);
  for (const Value *RV : rets) {
    PVs r = evalPtr(RV, kf, rem - 1);
    out.insert(out.end(), r.begin(), r.end());
  }
  if (pvsHaveParamOf(out, G)) {
    Frame bf;
    bf.F = G;
    bf.call = CB;
    bf.parent = fr;
    bf.rem = rem - 1;
    out.clear();
    for (const Value *RV : rets) {
      PVs r = evalPtr(RV, &bf, rem - 1);
      out.insert(out.end(), r.begin(), r.end());
    }
  }
  foldStack_.erase(G);
  bool useful = false;
  for (const PV &p : out)
    if (p.isAddr ? p.a.base->kind != PBase::Opaque : p.other->k != AV::Unknown)
      useful = true;
  if (!useful)
    return {addrPV(retBase(CB), nullptr)};
  return out;
}

PVs Engine::computePtr(const Value *V, Frame *fr, int rem) {
  if (auto *GV = dyn_cast<GlobalVariable>(V))
    return {addrPV(globalBase(GV), GV->getValueType())};
  if (auto *F = dyn_cast<Function>(V))
    return {otherPV(fnAV(F))};
  if (auto *GA = dyn_cast<GlobalAlias>(V))
    return evalPtr(GA->getAliasee(), fr, rem);
  if (isa<ConstantPointerNull>(V))
    return {otherPV(intAV(0, DL.getPointerSizeInBits()))};
  if (isa<UndefValue>(V))
    return {otherPV(unknownAV("undef"))};
  if (auto *CI = dyn_cast<ConstantInt>(V))
    return {otherPV(intAV(CI->getValue()))};

  if (auto *G = dyn_cast<GEPOperator>(V)) {
    PVs base = evalPtr(G->getPointerOperand(), fr, rem);
    PVs out;
    for (PV &p : base) {
      if (p.isAddr) {
        Addr A = p.a;
        if (applyGEP(A, G)) {
          PV q;
          q.isAddr = true;
          q.a = std::move(A);
          out.push_back(std::move(q));
        } else {
          out.push_back(addrPV(opaqueBase("pointer arithmetic"), nullptr));
        }
      } else if (isa<Constant>(G->getPointerOperand())) {
        // offsetof written as the address of a member of a null object
        APInt off(DL.getIndexSizeInBits(G->getPointerAddressSpace()), 0);
        if (p.other->k == AV::Int && G->accumulateConstantOffset(DL, off))
          out.push_back(otherPV(intAV(p.other->v + off.getSExtValue(), DL.getPointerSizeInBits())));
        else
          out.push_back(otherPV(unknownAV("pointer arithmetic on a non-address")));
      }
      // A member of a null or undefined pointer that came in as one of several
      // alternatives designates nothing and is left out.
    }
    if (out.empty() && !base.empty())
      out.push_back(addrPV(opaqueBase("member of a non-address"), nullptr));
    return out;
  }

  if (auto *Op = dyn_cast<Operator>(V)) {
    switch (Op->getOpcode()) {
    case Instruction::BitCast:
    case Instruction::AddrSpaceCast:
    case Instruction::IntToPtr:
    case Instruction::PtrToInt:
    case Instruction::ZExt:
    case Instruction::SExt:
    case Instruction::Trunc:
    case Instruction::Freeze:
      return evalPtr(Op->getOperand(0), fr, rem);
    default:
      break;
    }
  }

  if (auto *AI = dyn_cast<AllocaInst>(V))
    return {addrPV(localBase(AI), AI->getAllocatedType())};

  if (auto *LI = dyn_cast<LoadInst>(V)) {
    PVs locs = evalPtr(LI->getPointerOperand(), fr, rem);
    PVs out;
    for (PV &p : locs) {
      if (!p.isAddr) {
        out.push_back(addrPV(opaqueBase("load through a non-address"), nullptr));
        continue;
      }
      const PBase &b = *p.a.base;
      if (b.kind == PBase::Global && b.gv->isConstant() && b.gv->hasDefinitiveInitializer() &&
          constPath(p.a)) {
        APInt off(64, pathOff(p.a), true);
        if (Constant *C = ConstantFoldLoadFromConst(
                const_cast<Constant *>(b.gv->getInitializer()), LI->getType(), off, DL)) {
          PVs r = evalPtr(C, nullptr, rem);
          out.insert(out.end(), r.begin(), r.end());
          continue;
        }
      }
      out.push_back(addrPV(derefBase(p.a, LI), nullptr));
    }
    return out;
  }

  if (auto *A = dyn_cast<Argument>(V))
    return paramPtr(A, fr, rem);
  if (auto *CB = dyn_cast<CallBase>(V))
    return callPtr(CB, fr, rem);

  if (auto *PN = dyn_cast<PHINode>(V)) {
    // A pointer that a loop advances by whole elements (p = phi(init, p + k)) designates
    // some element of the sequence init points into: the step becomes a variable index.
    std::vector<const GEPOperator *> steps;
    PVs out;
    for (const Use &U : PN->incoming_values()) {
      const auto *G = dyn_cast<GEPOperator>(U.get()->stripPointerCasts());
      if (G && G->getNumIndices() == 1 && G->getPointerOperand()->stripPointerCasts() == PN) {
        steps.push_back(G);
        continue;
      }
      PVs r = evalPtr(U.get(), fr, rem);
      out.insert(out.end(), r.begin(), r.end());
    }
    if (steps.empty())
      return out;
    PVs stepped;
    for (PV &p : out) {
      if (!p.isAddr) {
        stepped.push_back(p);
        continue;
      }
      for (const GEPOperator *G : steps) {
        Type *ety = G->getSourceElementType();
        Addr A = p.a;
        if (ety->isSized() && ptrIndex(*this, A, DL.getTypeAllocSize(ety), nullptr)) {
          PV q;
          q.isAddr = true;
          q.a = std::move(A);
          stepped.push_back(std::move(q));
        } else {
          stepped.push_back(addrPV(opaqueBase("pointer arithmetic"), nullptr));
        }
      }
    }
    return stepped;
  }
  if (auto *SI = dyn_cast<SelectInst>(V)) {
    PVs out = evalPtr(SI->getTrueValue(), fr, rem);
    PVs r = evalPtr(SI->getFalseValue(), fr, rem);
    out.insert(out.end(), r.begin(), r.end());
    return out;
  }
  if (auto *I = dyn_cast<Instruction>(V))
    return {addrPV(opaqueBase(std::string("pointer from ") + I->getOpcodeName()), nullptr)};
  return {addrPV(opaqueBase("constant expression"), nullptr)};
}

} // namespace resdep
