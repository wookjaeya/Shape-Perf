// Value layer: abstract value of an SSA value, with the writers of every
// location that is read.
#include "engine.h"

#include "llvm/Analysis/ConstantFolding.h"
#include "llvm/IR/Constants.h"
#include "llvm/IR/DebugInfoMetadata.h"
#include "llvm/IR/IntrinsicInst.h"

using namespace llvm;

namespace resdep {

// ---------------------------------------------------------------- leaves

AVp Engine::intAV(uint64_t v, unsigned bits) const {
  auto n = std::make_shared<AV>();
  n->k = AV::Int;
  n->bits = bits;
  n->v = bits >= 64 ? v : (v & ((uint64_t(1) << bits) - 1));
  return n;
}

AVp Engine::intAV(const APInt &v) const {
  if (v.getBitWidth() > 64)
    return unknownAV("integer wider than 64 bits");
  return intAV(v.getZExtValue(), v.getBitWidth());
}

AVp Engine::strAV(const std::string &s) const {
  auto n = std::make_shared<AV>();
  n->k = AV::Str;
  n->s = s;
  return n;
}

AVp Engine::fnAV(const Function *F) const {
  auto n = std::make_shared<AV>();
  n->k = AV::Fn;
  n->s = F->getName().str();
  return n;
}

AVp Engine::unknownAV(const std::string &why, const std::string &cut) const {
  auto n = std::make_shared<AV>();
  n->k = AV::Unknown;
  n->s = why;
  n->cut = cut;
  return n;
}

AVp Engine::paramLeaf(const Function *F, unsigned idx, const std::string &cut) const {
  auto n = std::make_shared<AV>();
  n->k = AV::Param;
  n->s = F->getName().str();
  n->index = idx;
  n->cut = cut;
  n->pf.push_back(F);
  return n;
}

Site Engine::siteOf(const Instruction *I) const {
  Site s;
  if (const DebugLoc &DL_ = I->getDebugLoc()) {
    s.file = cleanFile(DL_->getFilename());
    s.line = DL_.getLine();
    s.col = DL_.getCol();
  } else if (const DISubprogram *SP = I->getFunction()->getSubprogram()) {
    s.file = cleanFile(SP->getFilename());
  }
  return s;
}

AVp Engine::retAV(const CallBase *CB, const std::string &cut) {
  auto n = std::make_shared<AV>();
  n->k = AV::Ret;
  const Function *G = dyn_cast<Function>(CB->getCalledOperand()->stripPointerCasts());
  n->s = G ? G->getName().str() : "";
  n->site = siteOf(CB);
  n->hasSite = true;
  auto it = apiId.find(CB);
  if (it != apiId.end())
    n->apiCall = it->second;
  n->cut = cut;
  return n;
}

static void mergePf(std::vector<const Function *> &dst, const std::vector<const Function *> &src) {
  for (const Function *F : src)
    if (std::find(dst.begin(), dst.end(), F) == dst.end())
      dst.push_back(F);
}

// ---------------------------------------------------------------- composites

AVp Engine::mkPhi(std::vector<AVp> alts) {
  std::vector<AVp> flat;
  // Alternatives that differ only in their index variables are one
  // alternative, without index variables.
  std::map<std::string, size_t> seen;
  auto add = [&](const AVp &x) {
    auto it = seen.find(avKey0(x));
    if (it == seen.end()) {
      seen[avKey0(x)] = flat.size();
      flat.push_back(x);
    } else if (avKey(flat[it->second]) != avKey(x)) {
      flat[it->second] = stripAV(flat[it->second], [](const Value *) { return false; }, true);
    }
  };
  for (AVp &a : alts) {
    if (!a)
      continue;
    if (a->k == AV::Phi) {
      for (const AVp &kk : a->kids)
        add(kk);
    } else {
      add(a);
    }
  }
  if (flat.empty())
    return unknownAV("no value");
  if (flat.size() == 1)
    return flat[0];
  // The truncation marks go last.
  std::vector<AVp> marks;
  for (auto it = flat.begin(); it != flat.end();) {
    if ((*it)->k == AV::Unknown && !(*it)->cut.empty()) {
      marks.push_back(*it);
      it = flat.erase(it);
    } else {
      ++it;
    }
  }
  if ((int)flat.size() > B.maxAlts) {
    flat.resize(B.maxAlts);
    bool have = false;
    for (const AVp &m : marks)
      have |= m->cut == kMaxAlts;
    if (!have)
      marks.push_back(unknownAV("more alternatives than max_alts", kMaxAlts));
  }
  auto n = std::make_shared<AV>();
  n->k = AV::Phi;
  unsigned total = 1;
  bool over = false;
  for (const AVp &a : flat) {
    if (!n->kids.empty() && total + a->size > (unsigned)B.maxNodes) {
      over = true;
      break;
    }
    n->kids.push_back(a);
    total += a->size;
    mergePf(n->pf, a->pf);
  }
  if (over) {
    bool have = false;
    for (const AVp &m : marks)
      have |= m->cut == kMaxNodes;
    if (!have)
      marks.push_back(unknownAV("value larger than max_nodes", kMaxNodes));
  }
  for (const AVp &m : marks) {
    n->kids.push_back(m);
    total += 1;
  }
  n->size = total;
  if (n->kids.size() == 1)
    return n->kids[0];
  return n;
}

static bool foldInt(const std::string &op, const APInt &a, const APInt &b, bool uns, APInt &r) {
  unsigned w = a.getBitWidth();
  auto bit = [&](bool x) { r = APInt(1, x ? 1 : 0); return true; };
  if (op == "add") { r = a + b; return true; }
  if (op == "sub") { r = a - b; return true; }
  if (op == "mul") { r = a * b; return true; }
  if (op == "and") { r = a & b; return true; }
  if (op == "or") { r = a | b; return true; }
  if (op == "xor") { r = a ^ b; return true; }
  if (op == "shl") { if (b.uge(w)) return false; r = a.shl(b); return true; }
  if (op == "lshr") { if (b.uge(w)) return false; r = a.lshr(b); return true; }
  if (op == "ashr") { if (b.uge(w)) return false; r = a.ashr(b); return true; }
  if (op == "udiv") { if (b.isZero()) return false; r = a.udiv(b); return true; }
  if (op == "urem") { if (b.isZero()) return false; r = a.urem(b); return true; }
  if (op == "sdiv") { if (b.isZero() || (a.isMinSignedValue() && b.isAllOnes())) return false; r = a.sdiv(b); return true; }
  if (op == "srem") { if (b.isZero() || (a.isMinSignedValue() && b.isAllOnes())) return false; r = a.srem(b); return true; }
  if (op == "eq") return bit(a == b);
  if (op == "ne") return bit(a != b);
  if (op == "lt") return bit(uns ? a.ult(b) : a.slt(b));
  if (op == "le") return bit(uns ? a.ule(b) : a.sle(b));
  if (op == "gt") return bit(uns ? a.ugt(b) : a.sgt(b));
  if (op == "ge") return bit(uns ? a.uge(b) : a.sge(b));
  return false;
}

AVp Engine::mkBinop(const std::string &op, AVp l, AVp r, bool isUnsigned, unsigned bits) {
  if (l->k == AV::Int && r->k == AV::Int && l->bits == r->bits && l->bits > 0) {
    APInt res;
    if (foldInt(op, APInt(l->bits, l->v), APInt(r->bits, r->v), isUnsigned, res))
      return intAV(res);
  }
  auto n = std::make_shared<AV>();
  n->k = AV::Binop;
  n->s = op;
  n->isUnsigned = isUnsigned;
  n->bits = bits;
  n->size = 1 + l->size + r->size;
  mergePf(n->pf, l->pf);
  mergePf(n->pf, r->pf);
  n->kids = {std::move(l), std::move(r)};
  return n;
}

static AVp castAV(Engine &E, const AVp &x, unsigned opcode, unsigned dstBits) {
  // Operands of guards: a value that is not constant keeps the cut of a trunc.
  if (opcode == Instruction::Trunc && E.kind() == 1 && x->k != AV::Int && x->k != AV::Phi &&
      (x->trunc == 0 || dstBits < x->trunc)) {
    auto n = std::make_shared<AV>(*x);
    n->keyCache.clear();
    n->keyCache0.clear();
    n->trunc = dstBits;
    return n;
  }
  if (x->k == AV::Int && dstBits <= 64 && x->bits <= 64 && x->bits > 0) {
    APInt a(x->bits, x->v);
    switch (opcode) {
    case Instruction::Trunc:
      return dstBits <= x->bits ? E.intAV(a.trunc(dstBits)) : x;
    case Instruction::ZExt:
      return dstBits >= x->bits ? E.intAV(a.zext(dstBits)) : x;
    case Instruction::SExt:
      return dstBits >= x->bits ? E.intAV(a.sext(dstBits)) : x;
    default:
      return x;
    }
  }
  if (x->k == AV::Phi) {
    std::vector<AVp> alts;
    for (const AVp &kk : x->kids)
      alts.push_back(castAV(E, kk, opcode, dstBits));
    return E.mkPhi(std::move(alts));
  }
  return x;
}

// ---------------------------------------------------------------- pointers

AVp Engine::baseAVof(const Addr &A, Frame *fr, int rem) {
  const PBase &b = *A.base;
  switch (b.kind) {
  case PBase::Deref:
    return loadAV(*b.ptrLoc, PointerType::getUnqual(M.getContext()), fr, rem);
  case PBase::Param:
    return paramLeaf(b.fn, b.idx, b.cut);
  case PBase::Ret:
    return retAV(cast<CallBase>(b.inst), b.cut);
  case PBase::Opaque:
    return unknownAV(b.text);
  default:
    return nullptr;
  }
}

static bool charLike(Type *t) {
  if (!t)
    return true;
  if (auto *AT = dyn_cast<ArrayType>(t))
    t = AT->getElementType();
  return t->isIntegerTy(8);
}

AVp Engine::addrAV(const Addr &A, Frame *fr, int rem) {
  const PBase &b = *A.base;
  if (b.kind == PBase::Global) {
    if (b.gv->isConstant() && b.gv->hasDefinitiveInitializer() && constPath(A) && charLike(A.curTy)) {
      std::string s;
      if (stringAt(b.gv, pathOff(A), s))
        return strAV(s);
    }
  } else if (b.kind != PBase::Local) {
    AVp base = baseAVof(A, fr, rem);
    if (canonPath(A.path).empty())
      return base;
    auto n = std::make_shared<AV>();
    n->k = AV::AddrK;
    n->addr = std::make_shared<Addr>(A);
    n->baseAV = base;
    n->size = 1 + base->size;
    n->pf = base->pf;
    return n;
  }
  auto n = std::make_shared<AV>();
  n->k = AV::AddrK;
  n->addr = std::make_shared<Addr>(A);
  return n;
}

AVp Engine::renderPVs(const PVs &pvs, Frame *fr, int rem) {
  std::vector<AVp> alts;
  for (const PV &p : pvs)
    alts.push_back(p.isAddr ? addrAV(p.a, fr, rem) : p.other);
  return mkPhi(std::move(alts));
}

AVp Engine::constAV(const Constant *C, int rem) {
  if (auto *CI = dyn_cast<ConstantInt>(C))
    return intAV(CI->getValue());
  if (C->getType()->isPointerTy())
    return renderPVs(evalPtr(C, nullptr, rem), nullptr, rem);
  if (isa<ConstantFP>(C))
    return unknownAV("float constant");
  if (isa<UndefValue>(C))
    return unknownAV("undef");
  return renderConst(C);
}

// The value a read of readTy at A sees in the initializer of GV.
AVp Engine::initAt(const GlobalVariable *GV, const Addr &A, Type *readTy, int rem) {
  Constant *Init = const_cast<Constant *>(GV->getInitializer());
  auto one = [&](int64_t off) -> AVp {
    if (readTy) {
      if (Constant *C = ConstantFoldLoadFromConst(Init, readTy, APInt(64, off, true), DL))
        return constAV(C, rem);
      return unknownAV("initializer not readable at this offset");
    }
    std::string s;
    if (stringAt(GV, off, s))
      return strAV(s);
    return unknownAV("initializer is not a string here");
  };
  if (constPath(A))
    return one(pathOff(A));
  if (Init->isNullValue()) // every element reads zero
    return readTy ? one(0) : strAV("");
  // Variable indices: every element the path can select.
  std::vector<const Step *> vars;
  int64_t fixed = 0;
  for (const Step &s : A.path) {
    if (s.kind == Step::Any) {
      if (s.count == 0 || s.stride <= 0)
        return unknownAV("variable index into a sequence of unknown length");
      vars.push_back(&s);
    } else {
      fixed += s.delta;
    }
  }
  std::vector<uint64_t> cur(vars.size(), 0);
  std::vector<AVp> alts;
  std::set<std::string> seen;
  while (true) {
    int64_t off = fixed;
    for (size_t i = 0; i < vars.size(); ++i)
      off += (int64_t)cur[i] * vars[i]->stride;
    AVp v = one(off);
    if (seen.insert(avKey(v)).second)
      alts.push_back(v);
    if ((int)alts.size() > B.maxAlts)
      break;
    size_t i = 0;
    for (; i < vars.size(); ++i) {
      if (++cur[i] < vars[i]->count)
        break;
      cur[i] = 0;
    }
    if (i == vars.size())
      break;
  }
  return mkPhi(std::move(alts));
}

// The steps of R below W, when the path of W is a prefix of the path of R
// (W designates an object that contains R). With `anyCovers`, a variable
// index of W also covers an index of R (constant or variable) over elements
// of the same size: W then designates some element of the sequence, R one of
// them.
static bool stepsBelow(const Addr &W, const Addr &R, std::vector<Step> &rest, bool anyCovers = false) {
  const std::vector<Step> &wp = W.path;
  if (W.base->key != R.base->key || wp.size() > R.path.size())
    return false;
  for (size_t i = 0; i < wp.size(); ++i) {
    const Step &a = wp[i], &b = R.path[i];
    if (anyCovers && a.kind == Step::Any) {
      if ((b.kind != Step::Any && b.kind != Step::Index) || a.stride <= 0 || a.stride != b.stride)
        return false;
      continue;
    }
    if (a.kind != b.kind || a.n != b.n)
      return false;
  }
  rest.assign(R.path.begin() + wp.size(), R.path.end());
  return true;
}

// True when a read through R starts at the first byte written through W, a
// write of `wsize` bytes (same offsets, or R below W with no offset and no
// variable index between, the write staying inside one element of each
// variable index of W).
static bool startsAtWrite(const Addr &W, int64_t wsize, const Addr &R) {
  if (Engine::constPath(W) && Engine::constPath(R))
    return Engine::pathOff(W) == Engine::pathOff(R);
  std::vector<Step> rest;
  if (!Engine::staysInElements(W, wsize) || !stepsBelow(W, R, rest, true))
    return false;
  for (const Step &s : rest)
    if (s.kind == Step::Any || s.delta != 0)
      return false;
  return true;
}

// The base is a global, a local, or a pointer read from such a place through
// constant steps only: the same base text then means the same pointer cell.
static bool plainBase(const Addr &A) {
  const PBase *b = A.base.get();
  for (int i = 0; i < Engine::kPlainBaseReads && b; ++i) {
    if (b->kind == PBase::Global || b->kind == PBase::Local)
      return true;
    if (b->kind != PBase::Deref || !Engine::constPath(*b->ptrLoc))
      return false;
    b = b->ptrLoc->base.get();
  }
  if (b)
    ++limitHit("plain_base_reads"); // not taken as one cell: the write's place (dst) is not given
  return false;
}

void Engine::collectFrom(const Addr &A, Type *readTy, int64_t rsize, Frame *fr, int rem,
                         std::vector<Src> &out, std::string &cut) {
  const PBase &b = *A.base;
  if (b.kind == PBase::Global && b.gv->hasInitializer()) {
    Src s;
    s.kind = Src::Init;
    s.value = initAt(b.gv, A, readTy, rem);
    out.push_back(std::move(s));
  }
  // The writers through the same base, then (for a pointer read from memory)
  // the writers through a pointer read from a cell that differs from this one
  // only by a variable index against a constant one (design.md 3.3 `cell`).
  std::vector<std::pair<const WEvent *, bool>> writers;
  auto it = windex.find(b.key);
  if (it != windex.end())
    for (const WEvent &E : it->second)
      writers.push_back({&E, false});
  if (b.kind == PBase::Deref) {
    auto st = windexStar.find(starKey(b));
    if (st != windexStar.end())
      for (const WEvent &E : st->second)
        if (E.dst.base->key != b.key && cellsMayMeet(*E.dst.base, b))
          writers.push_back({&E, true});
  }
  if (writers.empty())
    return;
  bool skipped = false, tooMany = false;
  // One writer can reach the location through several pointer alternatives:
  // it is listed once, without a scope when one alternative hits exactly.
  std::map<std::pair<const Instruction *, unsigned>, size_t> listed;
  for (const auto &w : writers) {
    const WEvent &E = *w.first;
    bool generalised = w.second;
    Rel r = relation(E, A, rsize);
    if (r == Rel::None)
      continue;
    auto lk = std::make_pair(E.inst, E.arg);
    auto li = listed.find(lk);
    if (li != listed.end()) {
      if (generalised)
        continue; // already listed through its own cell
      if (r == Rel::Exact)
        out[li->second].scope = nullptr;
      // reached through another pointer alternative with other index variables
      if (!out[li->second].dst.empty() && out[li->second].dstVars != addrVarKey(E.dst)) {
        out[li->second].dst.clear();
        out[li->second].inFn.clear();
      }
      continue;
    }
    if ((int)out.size() >= B.maxAlts) {
      tooMany = true;
      break;
    }
    listed[lk] = out.size();
    Src s;
    s.scope = r == Rel::Enclosing ? (extentAmbiguous(E) ? "maybe_enclosing" : "enclosing")
                                  : r == Rel::Part ? "part" : nullptr;
    s.cellMay = generalised;
    if (E.kind == WEvent::ApiOut) {
      s.kind = Src::ApiOut;
      s.text = apiId[cast<CallBase>(E.inst)];
      s.arg = E.arg;
      if (r == Rel::Exact && !generalised && rem > 0)
        keyAt(cast<CallBase>(E.inst), E.arg, A, rem - 1, s.keyAt);
      out.push_back(std::move(s));
      continue;
    }
    s.site = siteOf(E.inst);
    s.hasSite = true;
    if (E.kind == WEvent::Escape) {
      s.kind = Src::PassedTo;
      s.text = E.fn;
      s.arg = E.arg;
      s.inst = E.inst;
      out.push_back(std::move(s));
      continue;
    }
    if (rem <= 0) {
      skipped = true;
      listed.erase(lk);
      continue;
    }
    switch (E.kind) {
    case WEvent::Store:
      s.kind = Src::Store;
      s.value = eval(E.val, fr, rem - 1);
      s.inst = E.inst;
      break;
    case WEvent::Memset: {
      s.kind = Src::Store;
      s.fn = E.fn;
      AVp byte = eval(E.val, fr, rem - 1);
      if (byte->k == AV::Int && byte->v == 0 && readTy && readTy->isIntegerTy())
        byte = intAV(0, readTy->getIntegerBitWidth());
      s.value = byte;
      break;
    }
    case WEvent::BoundedString:
      s.fn = E.fn;
      if (readTy) {
        // The written bytes form a string, not a scalar of the read type.
        s.kind = Src::Store;
        s.value = unknownAV("scalar read from a string buffer");
        break;
      }
      s.kind = Src::BoundedString;
      for (const Value *a : E.args) {
        AVp v = eval(a, fr, rem - 1);
        if (a->getType()->isPointerTy())
          v = withPointee(v, fr, rem - 1);
        s.args.push_back(v);
      }
      break;
    case WEvent::Fmt: {
      s.kind = Src::Fmt;
      s.fn = E.fn;
      if (E.val) {
        AVp f = eval(E.val, fr, rem - 1);
        if (f->k == AV::Str) {
          s.text = f->s;
          s.hasFmt = true;
        }
      } else {
        s.text = "%s";
        s.hasFmt = true;
      }
      for (const Value *a : E.args) {
        AVp v = eval(a, fr, rem - 1);
        if (a->getType()->isPointerTy())
          v = withPointee(v, fr, rem - 1);
        s.args.push_back(v);
      }
      break;
    }
    case WEvent::Copy: {
      s.kind = Src::CopyFrom;
      s.fn = E.fn;
      AVp v;
      if (readTy && constPath(A) && constPath(E.dst) && r != Rel::Part) {
        // The read sees the bytes at the same distance inside the source.
        int64_t d = pathOff(A) - pathOff(E.dst);
        std::vector<AVp> alts;
        for (PV &p : evalPtr(E.val, fr, rem - 1)) {
          if (!p.isAddr)
            continue;
          Addr S = p.a;
          if (d == 0 || addOffset(S, d))
            alts.push_back(loadAV(S, readTy, fr, rem - 1));
        }
        if (!alts.empty())
          v = mkPhi(std::move(alts));
      } else if (readTy && r != Rel::Part) {
        // A variable index below the copied object: the same steps taken in
        // the source, when the source is seen as an object of the same type.
        // A destination with a variable index (a copy of one object into
        // some row of an array: the copy is the size of the destination's
        // type and stays inside one element) covers a read of any row of
        // that array, at the same stride and type; the read then sees the
        // same field of the source rows.
        bool varDst = !constPath(E.dst);
        std::vector<Step> rest;
        bool oneObject = !varDst || (E.size >= 0 && E.dst.curTy && E.dst.curTy->isSized() &&
                                     E.size == (int64_t)DL.getTypeAllocSize(E.dst.curTy) &&
                                     Engine::staysInElements(E.dst, E.size));
        if (oneObject && stepsBelow(E.dst, A, rest, varDst)) {
          // A variable row of the destination read at a constant row, whose
          // index variable also selects a row of the source: that source row.
          std::map<std::string, int64_t> rowOf;
          for (size_t i = 0; i < E.dst.path.size(); ++i)
            if (E.dst.path[i].kind == Step::Any && !E.dst.path[i].vid.empty() &&
                A.path[i].kind == Step::Index)
              rowOf[E.dst.path[i].vid] = A.path[i].n;
          std::vector<AVp> alts;
          for (PV &p : evalPtr(E.val, fr, rem - 1)) {
            if (!p.isAddr || (p.a.curTy && p.a.curTy != E.dst.curTy) || (varDst && !p.a.curTy))
              continue;
            Addr S = p.a;
            bool outside = false;
            for (Step &st : S.path) {
              auto ro = st.kind == Step::Any ? rowOf.find(st.vid) : rowOf.end();
              if (ro == rowOf.end())
                continue;
              if (st.count && (uint64_t)ro->second >= st.count) {
                outside = true; // the source has no such row: the copy does not write it
                break;
              }
              st.kind = Step::Index;
              st.n = ro->second;
              st.delta = ro->second * st.stride;
              st.var = nullptr;
              st.vid.clear();
              s.rowsPinned = true;
            }
            if (outside)
              continue;
            S.path.insert(S.path.end(), rest.begin(), rest.end());
            S.curTy = A.curTy;
            alts.push_back(loadAV(S, readTy, fr, rem - 1));
          }
          if (!alts.empty())
            v = mkPhi(std::move(alts));
        }
      }
      if (!v) {
        // The value is the source object as a whole. A read that does not
        // start at the first copied byte does not know its distance into the
        // source: its value is not known (design.md 3.12). A copy of unknown
        // length through a variable index can start elements before the read.
        s.offsetLost = r != Rel::Part && !startsAtWrite(E.dst, E.size, A);
        v = s.offsetLost ? unknownAV("copy of a whole object read inside it at a distance not known")
                         : withPointee(eval(E.val, fr, rem - 1), fr, rem - 1);
      }
      s.value = v;
      break;
    }
    default:
      listed.erase(lk);
      continue;
    }
    if ((E.kind == WEvent::Store || s.kind == Src::BoundedString) &&
        r == Rel::Exact && !generalised && plainBase(E.dst)) {
      std::vector<Step> path = canonPath(E.dst.path);
      if (std::any_of(path.begin(), path.end(), [](const Step &step) { return !step.vid.empty(); })) {
        s.dst = std::move(path);
        s.dstVars = addrVarKey(E.dst);
        s.inFn = E.inst->getFunction()->getName().str();
      }
    }
    out.push_back(std::move(s));
  }
  if (tooMany)
    cut = kMaxAlts;
  else if (skipped)
    cut = boundName();
}

static unsigned srcSize(const Src &s) {
  unsigned n = 0;
  if (s.value)
    n += s.value->size;
  for (const AVp &a : s.args)
    n += a->size;
  return n;
}

static void srcPf(std::vector<const Function *> &dst, const Src &s) {
  if (s.value)
    mergePf(dst, s.value->pf);
  for (const AVp &a : s.args)
    mergePf(dst, a->pf);
}

static std::string typeTag(Type *t) {
  if (!t)
    return "?";
  if (t->isIntegerTy())
    return "i" + std::to_string(t->getIntegerBitWidth());
  if (t->isPointerTy())
    return "p";
  return "t" + std::to_string(t->getTypeID());
}

// Drop writer lists that make the value larger than max_nodes; the API
// writers are kept because they cost one node each.
static void fitFrom(Engine &E, AV &n, unsigned baseSize) {
  unsigned total = baseSize;
  for (const Src &s : n.from)
    total += srcSize(s);
  if (total > (unsigned)E.B.maxNodes) {
    std::vector<Src> kept;
    for (Src &s : n.from)
      if (s.kind == Src::ApiOut || s.kind == Src::PassedTo)
        kept.push_back(std::move(s));
    n.from = std::move(kept);
    n.cut = Engine::kMaxNodes;
    total = baseSize;
  }
  n.size = total;
  for (const Src &s : n.from)
    srcPf(n.pf, s);
}

AVp Engine::loadAV(const Addr &A, Type *Ty, Frame *fr, int rem) {
  const PBase &b = *A.base;
  if (b.kind == PBase::Global && b.gv->isConstant() && b.gv->hasDefinitiveInitializer() && Ty) {
    if (constPath(A)) {
      if (Constant *C = ConstantFoldLoadFromConst(const_cast<Constant *>(b.gv->getInitializer()),
                                                  Ty, APInt(64, pathOff(A), true), DL))
        return constAV(C, rem);
    } else {
      // A constant global has no writer: a variable index reads one of the
      // elements of the initializer.
      return initAt(b.gv, A, Ty, rem);
    }
  }
  std::string ipKey = addrKey(A) + "|" + typeTag(Ty);
  std::string key = ipKey + "|" + std::to_string(memoTag(rem)) + "|" + addrVarKey(A);
  if (!fr) {
    auto it = memoLoad_.find(key);
    if (it != memoLoad_.end())
      return it->second;
  }
  if (!inProgLoad_.insert(ipKey).second) {
    ++cycleCuts_;
    return unknownAV("cyclic value");
  }
  uint64_t before = cycleCuts_;
  auto n = std::make_shared<AV>();
  n->k = AV::Load;
  n->addr = std::make_shared<Addr>(A);
  n->baseAV = baseAVof(A, fr, rem);
  if (Ty && Ty->isIntegerTy())
    n->bits = Ty->getIntegerBitWidth();
  int64_t rsize = Ty && Ty->isSized() ? (int64_t)DL.getTypeStoreSize(Ty) : -1;
  n->hasFrom = true;
  collectFrom(A, Ty, rsize, fr, rem, n->from, n->cut);
  if (n->baseAV)
    mergePf(n->pf, n->baseAV->pf);
  fitFrom(*this, *n, 1 + (n->baseAV ? n->baseAV->size : 0));
  inProgLoad_.erase(ipKey);
  if (!fr && (cycleCuts_ == before ||
              (inProgPV_.empty() && inProgAV_.empty() && inProgLoad_.empty())))
    memoLoad_[key] = n;
  return n;
}

// The compiler folds the address of a first member into the address of its
// aggregate (&G.Name is @G). Walk down the members at offset 0 to a char
// array; the path keeps the zero steps (they are not emitted).
static bool descendToChars(const DataLayout &DL, Addr &A) {
  Type *t = A.curTy;
  std::vector<Step> steps;
  int i = 0;
  for (; i < Engine::kFirstMemberCharsDepth && t; ++i) {
    if (charLike(t)) {
      A.path.insert(A.path.end(), steps.begin(), steps.end());
      A.curTy = t;
      return true;
    }
    Step s;
    if (auto *ST = dyn_cast<StructType>(t)) {
      if (ST->isOpaque() || ST->getNumElements() == 0)
        return false;
      s.kind = Step::Field;
      t = ST->getElementType(0);
    } else if (auto *AT = dyn_cast<ArrayType>(t)) {
      s.kind = Step::Index;
      s.stride = DL.getTypeAllocSize(AT->getElementType());
      s.count = AT->getNumElements();
      t = AT->getElementType();
    } else {
      return false;
    }
    steps.push_back(s);
  }
  if (i == Engine::kFirstMemberCharsDepth && t)
    ++limitHit("first_member_chars_depth"); // not taken as a string: the address stays as it is
  return false;
}

// For a pointer that is read as a string or buffer: add the writers of the
// bytes it points at.
// The call that wrote the read location A through an out argument that is a
// parameter p of the call's function plus a constant offset had p equal to A
// minus that offset. Its key arguments evaluated with p bound so, when they
// differ from the call's own (the call is in a function that serves several
// objects, e.g. the rows of a table, and A is in one of them).
void Engine::keyAt(const CallBase *CB, unsigned outArg, const Addr &A, int rem,
                   std::vector<std::pair<unsigned, AVp>> &out) {
  const PBase &b = *A.base;
  if (!constPath(A) || (b.kind != PBase::Global && b.kind != PBase::Local))
    return;
  const Function *G = dyn_cast<Function>(CB->getCalledOperand()->stripPointerCasts());
  auto api = G ? apis.find(G->getName().str()) : apis.end();
  if (api == apis.end() || outArg >= CB->arg_size())
    return;
  const Value *O = CB->getArgOperand(outArg);
  APInt off(DL.getIndexTypeSizeInBits(O->getType()), 0);
  const auto *P = dyn_cast<Argument>(O->stripAndAccumulateConstantOffsets(DL, off, /*AllowNonInbounds=*/true));
  if (!P || P->getParent() != CB->getFunction())
    return;
  // the address p held: A without the trailing member steps that make up the offset
  Addr Pp = A;
  int64_t d = off.getSExtValue();
  while (d > 0 && !Pp.path.empty() && Pp.path.back().kind == Step::Field) {
    d -= Pp.path.back().delta;
    Pp.path.pop_back();
  }
  if (d != 0)
    return;
  Type *t = b.kind == PBase::Global ? b.gv->getValueType() : b.ai->getAllocatedType();
  for (const Step &st : Pp.path) {
    if (st.kind == Step::Field && isa<StructType>(t) && (unsigned)st.n < cast<StructType>(t)->getNumElements())
      t = cast<StructType>(t)->getElementType(st.n);
    else if ((st.kind == Step::Index || st.kind == Step::Any) && isa<ArrayType>(t))
      t = cast<ArrayType>(t)->getElementType();
    else
      return;
  }
  Pp.curTy = t;
  Frame fr;
  fr.F = CB->getFunction();
  fr.rem = rem;
  PV pv;
  pv.isAddr = true;
  pv.a = Pp;
  fr.pv[P->getArgNo()] = {pv};
  fr.av[P->getArgNo()] = addrAV(Pp, nullptr, rem);
  for (const ApiArg &a : api->second.args) {
    if (a.role != "key" || a.index >= CB->arg_size())
      continue;
    const Value *arg = CB->getArgOperand(a.index);
    AVp own = eval(arg, nullptr, rem);
    AVp v = eval(arg, &fr, rem);
    if (a.via != "location" && arg->getType()->isPointerTy()) {
      own = withPointee(own, nullptr, rem - 1);
      v = withPointee(v, &fr, rem - 1);
    }
    if (avKey(v) != avKey(own))
      out.push_back({a.index, v});
  }
}

AVp Engine::withPointee(const AVp &a, Frame *fr, int rem) {
  if (a->k == AV::AddrK && !a->hasFrom) {
    Addr A = *a->addr;
    if (!charLike(A.curTy) && !descendToChars(DL, A))
      return a;
    auto n = std::make_shared<AV>(*a);
    n->keyCache.clear();
    n->keyCache0.clear();
    n->vars = -1;
    n->addr = std::make_shared<Addr>(A);
    int64_t rsize = A.curTy && A.curTy->isSized() ? (int64_t)DL.getTypeAllocSize(A.curTy) : -1;
    n->hasFrom = true;
    n->pf.clear();
    if (n->baseAV)
      mergePf(n->pf, n->baseAV->pf);
    collectFrom(A, nullptr, rsize, fr, rem, n->from, n->cut);
    fitFrom(*this, *n, 1 + (n->baseAV ? n->baseAV->size : 0));
    return n;
  }
  if (a->k == AV::Phi) {
    std::vector<AVp> alts;
    for (const AVp &kk : a->kids)
      alts.push_back(withPointee(kk, fr, rem));
    return mkPhi(std::move(alts));
  }
  return a;
}

// ---------------------------------------------------------------- evaluation

static Frame *frameFor(const Value *V, Frame *fr) {
  if (!fr)
    return nullptr;
  if (auto *I = dyn_cast<Instruction>(V))
    return fr->F == I->getFunction() ? fr : nullptr;
  if (auto *A = dyn_cast<Argument>(V))
    return fr->F == A->getParent() ? fr : nullptr;
  return nullptr;
}

AVp Engine::eval(const Value *V, Frame *fr, int rem) {
  fr = frameFor(V, fr);
  MemoKey mk(V, memoTag(rem));
  auto &memo = fr ? fr->memoAV : memoAV_;
  auto it = memo.find(mk);
  if (it != memo.end())
    return it->second;
  auto ip = std::make_pair(V, fr);
  if (!inProgAV_.insert(ip).second) {
    ++cycleCuts_;
    return unknownAV(isa<PHINode>(V) ? "loop-carried value" : "cyclic value");
  }
  uint64_t before = cycleCuts_;
  AVp r = V->getType()->isPointerTy() ? renderPVs(evalPtr(V, fr, rem), fr, rem)
                                      : computeVal(V, fr, rem);
  inProgAV_.erase(ip);
  if (cycleCuts_ == before || (inProgPV_.empty() && inProgAV_.empty() && inProgLoad_.empty()))
    memo[mk] = r;
  return r;
}

AVp Engine::paramVal(const Argument *A, Frame *fr, int rem) {
  const Function *F = A->getParent();
  unsigned idx = A->getArgNo();
  if (fr) {
    if (fr->keep)
      return paramLeaf(F, idx);
    auto it = fr->av.find(idx);
    if (it != fr->av.end())
      return it->second;
    if (!fr->call)
      return paramVal(A, nullptr, rem); // a frame that binds some parameters only (keyAt)
    AVp r = idx < fr->call->arg_size() ? eval(fr->call->getArgOperand(idx), fr->parent, fr->rem)
                                       : unknownAV("missing argument");
    fr->av[idx] = r;
    return r;
  }
  std::vector<AVp> alts;
  auto cs = callSites.find(F);
  bool hasSites = cs != callSites.end() && !cs->second.empty();
  if (hasSites) {
    if (rem <= 0)
      return paramLeaf(F, idx, boundName());
    auto key = std::make_pair(F, idx);
    if (!inProgParam_.insert(key).second) {
      ++cycleCuts_;
      return unknownAV("recursive parameter");
    }
    for (const CallBase *CB : cs->second) {
      if (idx >= CB->arg_size())
        continue;
      if (const Pin *pin = pinOf(CB, F, idx)) {
        // a receiver-selected callback: the receiver is one of the rows that hold F
        for (const PV &p : pin->rows)
          alts.push_back(addrAV(p.a, nullptr, rem - 1));
        continue;
      }
      alts.push_back(stripAV(eval(CB->getArgOperand(idx), nullptr, rem - 1), keepOfCaller(CB, F)));
    }
    inProgParam_.erase(key);
  }
  if (!hasSites || open.count(F))
    alts.push_back(paramLeaf(F, idx));
  return mkPhi(std::move(alts));
}

AVp Engine::callVal(const CallBase *CB, Frame *fr, int rem) {
  const Function *G = dyn_cast<Function>(CB->getCalledOperand()->stripPointerCasts());
  if (!G)
    return unknownAV("indirect call");
  if (G->isDeclaration() || apis.count(G->getName().str()))
    return retAV(CB);
  if (rem <= 0)
    return retAV(CB, boundName());
  if (!foldStack_.insert(G).second)
    return retAV(CB);
  std::vector<const Value *> rets;
  for (const BasicBlock &BB : *G)
    if (auto *RI = dyn_cast<ReturnInst>(BB.getTerminator()))
      if (RI->getReturnValue())
        rets.push_back(RI->getReturnValue());
  std::vector<AVp> alts;
  Frame *kf = keepFrame(G);
  for (const Value *RV : rets)
    alts.push_back(eval(RV, kf, rem - 1));
  AVp r = mkPhi(alts);
  if (std::find(r->pf.begin(), r->pf.end(), G) != r->pf.end()) {
    Frame bf;
    bf.F = G;
    bf.call = CB;
    bf.parent = fr;
    bf.rem = rem - 1;
    alts.clear();
    for (const Value *RV : rets)
      alts.push_back(eval(RV, &bf, rem - 1));
    r = mkPhi(alts);
  }
  foldStack_.erase(G);
  if (r->k == AV::Unknown)
    return retAV(CB, r->cut);
  return stripAV(r, keepOfCaller(CB, G));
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

AVp Engine::computeVal(const Value *V, Frame *fr, int rem) {
  if (auto *CI = dyn_cast<ConstantInt>(V))
    return intAV(CI->getValue());
  if (isa<ConstantFP>(V))
    return unknownAV("float constant");
  if (isa<UndefValue>(V))
    return unknownAV("undef");
  if (auto *CE = dyn_cast<ConstantExpr>(V)) {
    if (CE->getOpcode() == Instruction::PtrToInt)
      return eval(CE->getOperand(0), fr, rem);
    if (Constant *C = ConstantFoldConstant(CE, DL))
      if (auto *CI = dyn_cast<ConstantInt>(C))
        return intAV(CI->getValue());
    return unknownAV("constant expression");
  }
  if (isa<Constant>(V))
    return unknownAV("aggregate constant");
  if (auto *A = dyn_cast<Argument>(V))
    return paramVal(A, fr, rem);

  const auto *I = cast<Instruction>(V);
  switch (I->getOpcode()) {
  case Instruction::Load: {
    const auto *LI = cast<LoadInst>(I);
    std::vector<AVp> alts;
    for (PV &p : evalPtr(LI->getPointerOperand(), fr, rem))
      alts.push_back(p.isAddr ? loadAV(p.a, LI->getType(), fr, rem)
                              : unknownAV("load through a non-address"));
    return mkPhi(std::move(alts));
  }
  case Instruction::Call:
  case Instruction::Invoke:
    return callVal(cast<CallBase>(I), fr, rem);
  case Instruction::PHI: {
    std::vector<AVp> alts;
    VarKeep keep = keepAcrossPhi(cast<PHINode>(I));
    for (const Use &U : cast<PHINode>(I)->incoming_values())
      alts.push_back(stripAV(eval(U.get(), fr, rem), keep));
    return mkPhi(std::move(alts));
  }
  case Instruction::Select: {
    AVp c = eval(I->getOperand(0), fr, rem);
    if (c->k == AV::Int)
      return eval(I->getOperand(c->v ? 1 : 2), fr, rem);
    return mkPhi({eval(I->getOperand(1), fr, rem), eval(I->getOperand(2), fr, rem)});
  }
  case Instruction::Trunc:
  case Instruction::ZExt:
  case Instruction::SExt: {
    AVp x = eval(I->getOperand(0), fr, rem);
    if (!I->getType()->isIntegerTy())
      return x;
    return castAV(*this, x, I->getOpcode(), I->getType()->getIntegerBitWidth());
  }
  case Instruction::PtrToInt:
  case Instruction::BitCast:
  case Instruction::Freeze:
    return eval(I->getOperand(0), fr, rem);
  case Instruction::ICmp: {
    bool uns = false;
    const char *op = predName(cast<ICmpInst>(I)->getPredicate(), uns);
    if (!op)
      return unknownAV("comparison");
    // Operands of guards: the width the operation is done at (the casts of
    // its operands are not in the value).
    Type *ot = I->getOperand(0)->getType();
    unsigned w = kind_ != 1 ? 0 : ot->isIntegerTy() ? ot->getIntegerBitWidth()
                                : ot->isPointerTy() ? DL.getPointerSizeInBits() : 0;
    return mkBinop(op, eval(I->getOperand(0), fr, rem), eval(I->getOperand(1), fr, rem), uns, w);
  }
  case Instruction::Add:
  case Instruction::Sub:
  case Instruction::Mul:
  case Instruction::UDiv:
  case Instruction::SDiv:
  case Instruction::URem:
  case Instruction::SRem:
  case Instruction::Shl:
  case Instruction::LShr:
  case Instruction::AShr:
  case Instruction::And:
  case Instruction::Or:
  case Instruction::Xor:
    return mkBinop(I->getOpcodeName(), eval(I->getOperand(0), fr, rem),
                   eval(I->getOperand(1), fr, rem), false,
                   kind_ == 1 && I->getType()->isIntegerTy() ? I->getType()->getIntegerBitWidth() : 0);
  default:
    return unknownAV(std::string("value of ") + I->getOpcodeName());
  }
}

} // namespace resdep
