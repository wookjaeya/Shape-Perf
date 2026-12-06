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

// True when a write of `wsize` bytes through W stays inside one element of
// each variable index of W (it ends inside the element of the innermost one;
// the elements of an inner array lie inside the elements of the outer ones).
bool Engine::staysInElements(const Addr &W, int64_t wsize) {
  const std::vector<Step> &p = W.path;
  size_t last = p.size();
  for (size_t i = 0; i < p.size(); ++i)
    if (p[i].kind == Step::Any)
      last = i;
  if (last == p.size())
    return true;
  if (wsize < 0 || p[last].stride <= 0)
    return false;
  int64_t off = 0;
  for (size_t j = last + 1; j < p.size(); ++j)
    off += p[j].delta;
  return off + wsize <= p[last].stride;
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

// ---------------------------------------------------------------- index variables
//
// A variable index step keeps the SSA value that is the index, so that two
// locations indexed by the same value can be known to be in the same row. The
// name is "<function>:%<instruction number>", "<function>:arg<k>", or, for a
// counter of a loop (an integer or a pointer that starts at element c and
// advances by s in the one latch of the loop header b), "<function>:iv<b>:<c>:<s>":
// two such counters of one header with the same c and s are equal in every
// iteration. Index arithmetic is taken not to wrap.

static const Function *fnOfVar(const Value *V) {
  if (auto *I = dyn_cast<Instruction>(V))
    return I->getFunction();
  if (auto *A = dyn_cast<Argument>(V))
    return A->getParent();
  return nullptr;
}

unsigned Engine::blockOrd(const BasicBlock *BB) {
  auto it = blockOrd_.find(BB);
  if (it == blockOrd_.end()) {
    unsigned n = 0;
    for (const BasicBlock &B2 : *BB->getParent())
      blockOrd_[&B2] = n++;
    it = blockOrd_.find(BB);
  }
  return it->second;
}

std::string Engine::ivPrefix(const PHINode *PN) {
  return PN->getFunction()->getName().str() + ":iv" + std::to_string(blockOrd(PN->getParent())) + ":";
}

// i = phi(c0, i + s) with constant c0 and s.
static bool intIv(const PHINode *PN, int64_t &c0, int64_t &s) {
  if (PN->getNumIncomingValues() != 2 || !PN->getType()->isIntegerTy() ||
      PN->getType()->getIntegerBitWidth() > 64)
    return false;
  for (unsigned i = 0; i < 2; ++i) {
    const auto *C = dyn_cast<ConstantInt>(PN->getIncomingValue(i));
    const auto *BO = dyn_cast<BinaryOperator>(PN->getIncomingValue(1 - i));
    if (!C || !BO)
      continue;
    const ConstantInt *K = nullptr;
    if (BO->getOpcode() == Instruction::Add) {
      if (BO->getOperand(0) == PN)
        K = dyn_cast<ConstantInt>(BO->getOperand(1));
      else if (BO->getOperand(1) == PN)
        K = dyn_cast<ConstantInt>(BO->getOperand(0));
      if (!K)
        continue;
      s = K->getSExtValue();
    } else if (BO->getOpcode() == Instruction::Sub && BO->getOperand(0) == PN) {
      K = dyn_cast<ConstantInt>(BO->getOperand(1));
      if (!K)
        continue;
      s = -K->getSExtValue();
    } else {
      continue;
    }
    c0 = C->getSExtValue();
    return s != 0;
  }
  return false;
}

VarSpec Engine::indexVar(const Value *V) {
  VarSpec vs;
  std::string ext;
  while (const auto *C = dyn_cast<CastInst>(V)) {
    if (isa<ZExtInst>(C))
      ext += "z";
    else if (isa<SExtInst>(C))
      ext += "s";
    else
      break;
    V = C->getOperand(0);
  }
  if (const auto *A = dyn_cast<Argument>(V)) {
    vs.root = A;
    vs.vid = A->getParent()->getName().str() + ":arg" + std::to_string(A->getArgNo());
  } else if (const auto *I = dyn_cast<Instruction>(V)) {
    vs.root = I;
    int64_t c0 = 0, s = 0;
    const auto *PN = dyn_cast<PHINode>(I);
    if (PN && intIv(PN, c0, s)) {
      vs.vid = ivPrefix(PN) + std::to_string(c0) + ":" + std::to_string(s);
      return vs;
    }
    auto it = instOrd.find(I);
    vs.vid = I->getFunction()->getName().str() + ":%" + std::to_string(it != instOrd.end() ? it->second : 0);
  } else {
    return vs;
  }
  if (!ext.empty())
    vs.vid += ":" + ext;
  return vs;
}

// The step selects element `start` + (the variable): only a pointer counter
// can absorb a first element other than 0 in its name.
static void setVar(Step &S, const VarSpec *vs, int64_t start, bool startKnown) {
  S.var = nullptr;
  S.vid.clear();
  if (!vs || !vs->root || !startKnown)
    return;
  if (vs->ptrIv) {
    S.var = vs->root;
    S.vid = vs->ivPrefix + std::to_string(start) + ":" + std::to_string(vs->ivStep);
  } else if (start == 0) {
    S.var = vs->root;
    S.vid = vs->vid;
  }
}

std::string Engine::addrVarKey(const Addr &A) {
  std::string k;
  for (const Step &s : A.path)
    if (s.kind == Step::Any)
      k += s.vid + ",";
  if (A.base && A.base->kind == PBase::Deref)
    k += "(" + addrVarKey(*A.base->ptrLoc) + ")";
  return k;
}

bool Engine::stripAddr(Addr &A, const VarKeep &keep) {
  bool changed = false;
  for (Step &s : A.path) {
    if (s.var && !keep(s.var)) {
      s.var = nullptr;
      s.vid.clear();
      changed = true;
    }
  }
  if (A.base && A.base->kind == PBase::Deref) {
    Addr inner = *A.base->ptrLoc;
    if (stripAddr(inner, keep)) {
      auto b = std::make_shared<PBase>(*A.base);
      b->ptrLoc = std::make_shared<Addr>(inner);
      A.base = b;
      changed = true;
    }
  }
  return changed;
}

bool Engine::avHasVars(const AV &a) {
  if (a.vars >= 0)
    return a.vars;
  bool r = false;
  if (a.addr)
    r = !addrVarKey(*a.addr).empty() && addrVarKey(*a.addr).find_first_not_of(",()") != std::string::npos;
  if (!r && a.baseAV)
    r = avHasVars(*a.baseAV);
  for (size_t i = 0; !r && i < a.kids.size(); ++i)
    r = avHasVars(*a.kids[i]);
  a.vars = r ? 1 : 0;
  return r;
}

// A copy of the value without the index variables that `keep` rejects. The
// writers of a location (`from`) are left alone unless `deep`: their index
// variables belong to the place of the write.
AVp Engine::stripAV(const AVp &a, const VarKeep &keep, bool deep) {
  if (!a)
    return a;
  if (!deep && !avHasVars(*a))
    return a;
  auto n = std::make_shared<AV>(*a);
  n->keyCache.clear();
  n->keyCache0.clear();
  n->vars = -1;
  bool changed = false;
  if (n->addr) {
    Addr A = *n->addr;
    if (stripAddr(A, keep)) {
      n->addr = std::make_shared<Addr>(A);
      changed = true;
    }
  }
  if (n->baseAV) {
    AVp b = stripAV(n->baseAV, keep, deep);
    if (b != n->baseAV) {
      n->baseAV = b;
      changed = true;
    }
  }
  for (AVp &k : n->kids) {
    AVp x = stripAV(k, keep, deep);
    if (x != k) {
      k = x;
      changed = true;
    }
  }
  if (deep) {
    for (Src &s : n->from) {
      if (!s.dst.empty()) {
        s.dst.clear();
        s.dstVars.clear();
        s.inFn.clear();
        changed = true;
      }
      if (s.value) {
        AVp x = stripAV(s.value, keep, true);
        if (x != s.value) {
          s.value = x;
          changed = true;
        }
      }
      for (AVp &x : s.args) {
        AVp y = stripAV(x, keep, true);
        if (y != x) {
          x = y;
          changed = true;
        }
      }
    }
  }
  return changed ? n : a;
}

void Engine::stripPVs(PVs &pvs, const VarKeep &keep) {
  for (PV &p : pvs) {
    if (p.isAddr)
      stripAddr(p.a, keep);
    else if (p.other)
      p.other = stripAV(p.other, keep);
  }
}

const DominatorTree &Engine::domTree(const Function *F) {
  auto &p = domTrees_[F];
  if (!p)
    p = std::make_unique<DominatorTree>(const_cast<Function &>(*F));
  return *p;
}

// An incoming value of a phi may have been computed in an earlier iteration
// than the current value of an index variable it used. That cannot be when
// the variable is defined in a block that strictly dominates the block of the
// phi (the variable is not defined again between the two), or is an argument,
// or belongs to another function.
VarKeep Engine::keepAcrossPhi(const PHINode *PN) {
  return [this, PN](const Value *V) {
    const auto *I = dyn_cast<Instruction>(V);
    if (!I || I->getFunction() != PN->getFunction())
      return true;
    return I->getParent() != PN->getParent() &&
           domTree(PN->getFunction()).dominates(I->getParent(), PN->getParent());
  };
}

// Values that cross a call keep only the index variables of the function that
// holds the call instruction (they are the ones of the current activation at
// the call), and none of the callee's own (recursion).
VarKeep Engine::keepOfCaller(const CallBase *CB, const Function *callee) {
  const Function *caller = CB->getFunction();
  return [caller, callee](const Value *V) {
    const Function *F = fnOfVar(V);
    return F == caller && F != callee;
  };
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
  int i = 0;
  for (; i < Engine::kFirstMemberViewDepth && t; ++i) {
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
  if (i == Engine::kFirstMemberViewDepth && t)
    ++limitHit("first_member_view_depth"); // the views are not reconciled: the GEP's view is taken
  A.path = saved;
  return false;
}

// Pointer arithmetic by whole elements of size `stride`.
// Returns 0: not understood, 1: an element was selected, 2: a byte offset was added.
static int ptrIndex(Engine &E, Addr &A, int64_t stride, const ConstantInt *C0,
                    const VarSpec *vs = nullptr) {
  const DataLayout &DL = E.DL;
  int64_t c = C0 ? C0->getSExtValue() : 0;
  // (a) another element of the array the last step already indexes. A constant
  // element outside the array (before it, or at or past its end) is not one of its
  // elements: the distance is taken in bytes from the object (d).
  bool outside = false;
  if (!A.path.empty()) {
    Step &L = A.path.back();
    if ((L.kind == Step::Index || L.kind == Step::Any) && L.stride == stride && stride > 0) {
      if (C0 && L.kind == Step::Index && L.count > 0 &&
          (L.n + c < 0 || (uint64_t)(L.n + c) >= L.count)) {
        outside = true;
      } else if (C0 && L.kind == Step::Index) {
        L.n += c;
        L.delta += c * stride;
        return 1;
      } else {
        bool wasIndex = L.kind == Step::Index;
        int64_t start = L.n;
        L.kind = Step::Any;
        L.n = 0;
        L.delta = 0;
        // element start + variable; a variable added to a variable is no variable
        setVar(L, C0 ? nullptr : vs, start, wasIndex);
        return 1;
      }
    }
  }
  // (b) the designated object is, or starts with, an array of such elements. A
  // constant element outside that array is a distance in bytes from the object (d):
  // a pointer to a character type may step over every byte of the object it points
  // into (C11 6.3.2.3p7), `((uint8 *)&G)[72]` is the byte 72 of G, not the element 72
  // of the first array of bytes G starts with.
  if (A.curTy && stride > 0 && !outside) {
    std::vector<Step> saved = A.path;
    Type *t = A.curTy;
    int i = 0;
    for (; i < Engine::kByteArraySearchDepth && t; ++i) {
      if (auto *AT = dyn_cast<ArrayType>(t)) {
        int64_t es = DL.getTypeAllocSize(AT->getElementType());
        if (es == stride) {
          if (C0 && (c < 0 || (uint64_t)c >= AT->getNumElements()))
            break; // outside the array: a distance in bytes (d)
          A.path.push_back(C0 ? indexStep(c, es, AT->getNumElements())
                              : anyStep(es, AT->getNumElements()));
          if (!C0)
            setVar(A.path.back(), vs, 0, true);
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
    if (i == Engine::kByteArraySearchDepth && t)
      ++limitHit("byte_array_search_depth"); // no such array found: (c) or a distance in bytes (d)
    A.path = saved;
  }
  // (c) a plain pointer value: element of the sequence it points into
  bool ptrBase = A.base->kind != PBase::Global && A.base->kind != PBase::Local;
  if (ptrBase && A.path.empty() && stride > 0) {
    A.path.push_back(C0 ? indexStep(c, stride, 0) : anyStep(stride, 0));
    if (!C0)
      setVar(A.path.back(), vs, 0, true);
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
    VarSpec vs;
    if (!C0)
      vs = indexVar(idx->get());
    int r = ptrIndex(*this, A, DL.getTypeAllocSize(srcTy), C0, &vs);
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
  bool outside = false; // a constant subscript outside its array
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
      if (!CI) {
        VarSpec vs = indexVar(idx->get());
        setVar(A.path.back(), &vs, 0, true);
      }
      outside |= CI && AT->getNumElements() > 0 &&
                 (CI->getSExtValue() < 0 || (uint64_t)CI->getSExtValue() >= AT->getNumElements());
      t = AT->getElementType();
    } else {
      return false;
    }
  }
  A.curTy = t;
  // A constant subscript outside its array (one past its end, for one) designates the
  // byte its distance from the object gives: the path is redone from the object by
  // that distance when it is constant and inside the object. Otherwise the index stays
  // outside its array, and the judgments that compare places take it as not placed
  // (indexOutside).
  if (outside && constPath(A) && (A.base->kind == PBase::Global || A.base->kind == PBase::Local)) {
    Type *root = A.base->kind == PBase::Global ? A.base->gv->getValueType() : A.base->ai->getAllocatedType();
    int64_t total = pathOff(A);
    if (root->isSized() && total >= 0 && total < (int64_t)DL.getTypeAllocSize(root)) {
      A.path.clear();
      A.curTy = root;
      if (total)
        descend(DL, A, total);
    }
  }
  // A view the declared type of the variable does not reconcile: a structure laid over a
  // cell of another type (`((Over *)&G.Tbl[0].Fn)->f1`, a `{pad; row}` view of a member
  // stepped by whole views). Its steps are appended under the cell the view starts at, so
  // a comparison of paths step by step matches its bytes with the wrong cells. When the
  // path is constant and inside the variable, it is redone from the variable by its byte
  // distance (as for a subscript outside its array); otherwise the address is not placed
  // (a pointer the analysis does not read, like other pointer arithmetic it does not
  // follow). Both are counted (views_not_reconciled). Addresses that start from a pointer
  // have no declared type to reconcile with.
  if ((A.base->kind == PBase::Global || A.base->kind == PBase::Local) && !indexOutside(A)) {
    Type *root = A.base->kind == PBase::Global ? A.base->gv->getValueType() : A.base->ai->getAllocatedType();
    if (root->isSized() && !followsDeclared(DL, root, A.path)) {
      int64_t total = pathOff(A);
      if (constPath(A) && total >= 0 && total < (int64_t)DL.getTypeAllocSize(root)) {
        A.path.clear();
        A.curTy = root;
        if (total)
          descend(DL, A, total);
        viewsPlacedByDistance_.insert(G);
        return true;
      }
      viewsNotPlaced_.insert(G);
      return false;
    }
  }
  return true;
}

// Whether a path in a variable of type T follows T step by step: every field step names a
// member of the structure it is in, at that member's offset, and every element step an
// element of the array it is in, by that array's element size. A union takes any view
// whose constant part lies in it (its members share its start and its IR type shows one
// member only). A byte offset step (inside a scalar) ends the path.
bool Engine::followsDeclared(const DataLayout &DL, Type *T, const std::vector<Step> &path) {
  for (size_t i = 0; i < path.size(); ++i) {
    const Step &st = path[i];
    if (auto *ST = dyn_cast<StructType>(T); ST && ST->hasName() && ST->getName().starts_with("union.")) {
      int64_t rest = 0;
      for (size_t j = i; j < path.size(); ++j)
        rest += path[j].delta;
      return rest >= 0 && rest < (int64_t)DL.getTypeAllocSize(ST);
    }
    if (st.kind == Step::Offset)
      return true;
    if (st.kind == Step::Field) {
      auto *ST = dyn_cast<StructType>(T);
      if (!ST || ST->isOpaque() || st.n < 0 || (uint64_t)st.n >= ST->getNumElements() ||
          (int64_t)DL.getStructLayout(ST)->getElementOffset(st.n) != st.delta)
        return false;
      T = ST->getElementType(st.n);
    } else {
      auto *AT = dyn_cast<ArrayType>(T);
      if (!AT || st.stride != (int64_t)DL.getTypeAllocSize(AT->getElementType()))
        return false;
      T = AT->getElementType();
    }
  }
  return true;
}

// Whether a constant index of A lies outside its array (before it, or at or past its
// end; an array whose number of elements is known). Such a step does not designate an
// element of the array, and a comparison of paths step by step (relation) does not match
// its bytes with the cells they are in.
bool Engine::indexOutside(const Addr &A) {
  for (const Step &st : A.path)
    if (st.kind == Step::Index && st.count > 0 && (st.n < 0 || (uint64_t)st.n >= st.count))
      return true;
  return false;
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
  // Alternatives that differ only in their index variables are one
  // alternative, without index variables.
  std::map<std::string, size_t> seen;
  auto none = [](const Value *) { return false; };
  PVs out;
  for (PV &p : pvs) {
    std::string k = p.isAddr ? "A" + addrKey(p.a) : "O" + avKey0(p.other);
    auto it = seen.find(k);
    if (it == seen.end()) {
      seen[k] = out.size();
      out.push_back(std::move(p));
      continue;
    }
    PV &q = out[it->second];
    if (p.isAddr) {
      if (addrVarKey(p.a) != addrVarKey(q.a))
        stripAddr(q.a, none);
    } else if (avKey(p.other) != avKey(q.other)) {
      q.other = stripAV(q.other, none, true);
    }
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
    if (!fr->call)
      return paramPtr(A, nullptr, rem); // a frame that binds some parameters only (keyAt)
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
      if (const Pin *pin = pinOf(CB, F, idx)) {
        // a receiver-selected callback: the receiver is one of the rows that hold F
        out.insert(out.end(), pin->rows.begin(), pin->rows.end());
        continue;
      }
      PVs r = evalPtr(CB->getArgOperand(idx), nullptr, rem - 1);
      stripPVs(r, keepOfCaller(CB, F));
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
  stripPVs(out, keepOfCaller(CB, G));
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
    VarKeep keep = keepAcrossPhi(PN);
    for (const Use &U : PN->incoming_values()) {
      const auto *G = dyn_cast<GEPOperator>(U.get()->stripPointerCasts());
      if (G && G->getNumIndices() == 1 && G->getPointerOperand()->stripPointerCasts() == PN) {
        steps.push_back(G);
        continue;
      }
      PVs r = evalPtr(U.get(), fr, rem);
      stripPVs(r, keep);
      out.insert(out.end(), r.begin(), r.end());
    }
    if (steps.empty())
      return out;
    // A counter: one value from before the loop and one step by a constant.
    VarSpec vs;
    if (PN->getNumIncomingValues() == 2 && steps.size() == 1)
      if (const auto *K = dyn_cast<ConstantInt>(steps[0]->idx_begin()->get()))
        if (!K->isZero()) {
          vs.root = PN;
          vs.ptrIv = true;
          vs.ivPrefix = ivPrefix(PN);
          vs.ivStep = K->getSExtValue();
        }
    PVs stepped;
    for (PV &p : out) {
      if (!p.isAddr) {
        stepped.push_back(p);
        continue;
      }
      for (const GEPOperator *G : steps) {
        Type *ety = G->getSourceElementType();
        Addr A = p.a;
        if (ety->isSized() && ptrIndex(*this, A, DL.getTypeAllocSize(ety), nullptr, &vs)) {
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
