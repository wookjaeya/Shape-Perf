// The member-extent assumption (design.md 5): a call to a function of another
// module that receives the address of member X of an object is taken to reach
// only X, not the whole object. It is used for the extent of the writes such a
// call may make and for judging whether a function address escapes through it.
// Calls to functions of the module are analysed through their code.
#include "engine.h"

#include "llvm/BinaryFormat/Dwarf.h"
#include "llvm/IR/Constants.h"
#include "llvm/IR/DebugInfo.h"
#include "llvm/IR/DebugInfoMetadata.h"

using namespace llvm;

namespace resdep {

std::set<std::string> diNames(const DIType *&t); // symbols.cpp

static const Function *calleeOf(const CallBase *CB) {
  return dyn_cast<Function>(CB->getCalledOperand()->stripPointerCasts());
}

// The IR type at the end of the first n steps of a path from the root type.
static Type *typeAlong(Type *t, const std::vector<Step> &p, size_t n) {
  for (size_t i = 0; i < n && t; ++i) {
    const Step &s = p[i];
    if (s.kind == Step::Field) {
      auto *ST = dyn_cast<StructType>(t);
      t = ST && (unsigned)s.n < ST->getNumElements() ? ST->getElementType(s.n) : nullptr;
    } else if (s.kind == Step::Index || s.kind == Step::Any) {
      auto *AT = dyn_cast<ArrayType>(t);
      t = AT ? AT->getElementType() : nullptr;
    } else {
      t = nullptr;
    }
  }
  return t;
}

// The debug type of the variable a base names.
static const DIType *diTypeOfBase(const PBase &b) {
  if (b.kind == PBase::Global) {
    SmallVector<DIGlobalVariableExpression *, 1> gves;
    b.gv->getDebugInfo(gves);
    return gves.empty() ? nullptr : gves.front()->getVariable()->getType();
  }
  if (b.kind == PBase::Local) {
    auto decls = findDbgDeclares(const_cast<AllocaInst *>(b.ai));
    if (!decls.empty() && decls.front()->getVariable() && !decls.front()->getExpression()->getFragmentInfo())
      return decls.front()->getVariable()->getType();
  }
  return nullptr;
}

// The names of the types found at offset 0 of an object of debug type t, level
// by level: level 0 is the object's own type, level 1 its first member (every
// member of a union, the element of an array), and so on.
static std::vector<std::set<std::string>> offsetZeroChain(const DIType *t) {
  std::vector<std::set<std::string>> levels;
  std::vector<const DIType *> cur{t};
  for (int depth = 0; !cur.empty(); ++depth) {
    if (depth >= Engine::kOffsetZeroDepth) {
      ++limitHit("offset_zero_depth"); // deeper types are not listed: a type there does not match
      break;
    }
    std::set<std::string> names;
    std::vector<const DIType *> next;
    for (const DIType *x : cur) {
      std::set<std::string> n = diNames(x);
      names.insert(n.begin(), n.end());
      const auto *C = dyn_cast_or_null<DICompositeType>(x);
      if (!C)
        continue;
      if (C->getTag() == dwarf::DW_TAG_array_type) {
        next.push_back(C->getBaseType());
        continue;
      }
      bool isUnion = C->getTag() == dwarf::DW_TAG_union_type;
      for (const DINode *e : C->getElements())
        if (const auto *D = dyn_cast<DIDerivedType>(e))
          if (D->getTag() == dwarf::DW_TAG_member && D->getOffsetInBits() == 0) {
            next.push_back(D->getBaseType());
            if (!isUnion)
              break;
          }
    }
    levels.push_back(std::move(names));
    cur = std::move(next);
  }
  return levels;
}

static bool meets(const std::set<std::string> &a, const std::set<std::string> &b) {
  for (const std::string &x : a)
    if (b.count(x))
      return true;
  return false;
}

// What the build's code of function `fn` is seen to do, through its parameter
// j, with the bytes outside [lo, hi) relative to the address it receives. An
// access seen there makes it Outside. What the summary could not place is
// collected: `other` (a use that is not placed, a length not known at the call,
// a callee defined twice, calls nested too deep, ...) and `handoff` (the pointer
// is handed on whole). A function whose code is not in the build (a C library
// function the summary does not model, for one), met through another
// function's code, shows nothing: it is collected as `other`, not taken to stay
// in [lo, hi) (only the call that received the member is under the assumption).
bool Engine::seenOutside(const std::string &fn, unsigned j, int64_t lo, int64_t hi,
                         const std::vector<std::optional<int64_t>> &argv, int depth, std::string &other,
                         std::string &handoff, std::string &copies, std::string &narrow,
                         std::vector<std::string> &printed, std::vector<std::string> &printedReads,
                         std::vector<std::tuple<std::string, int64_t, int64_t>> *lengths,
                         std::vector<std::string> *formatted) {
  auto note = [](std::string &w, const std::string &x) {
    if (w.empty())
      w = x;
  };
  if (depth > kMemberCallDepth) {
    ++limitHit("member_call_depth");
    note(other, "calls nested too deep");
    return false;
  }
  auto bf = buildFns.find(fn);
  if (bf == buildFns.end()) {
    note(other, fn + ": no code in the build");
    return false;
  }
  const BuildFn &f = bf->second;
  if (f.ambiguous) {
    note(other, fn + ": defined by more than one module");
    return false;
  }
  if (j >= f.params.size()) {
    note(f.vararg ? handoff : other, fn + (f.vararg ? ": passed as a variable argument" : ": argument beyond the parameters"));
    return false;
  }
  auto rs = f.reach.find(j);
  if (rs == f.reach.end()) {
    note(other, fn + ": no summary of the parameter");
    return false;
  }
  const ReachSum &r = rs->second;
  // complete but for copies of a length not known: those are given to the caller (G2), relative to the
  // address the top-level callee received, when it asks for them
  if (!r.complete && !(r.completeButLengths && lengths))
    note(other, fn + ": " + r.why);
  if (r.completeButLengths && lengths)
    for (const auto &[site, l, h] : r.lengths)
      lengths->push_back({site, l, h});
  // a function of fn's module whose code the summary used and that another module of the
  // build defines too: the code that runs is not shown (as for fn itself, above)
  for (const std::string &n : r.follows)
    if (auto nf = buildFns.find(n); nf != buildFns.end() && nf->second.ambiguous)
      note(other, n + ": defined by more than one module");
  if (!r.handoff.empty())
    note(handoff, fn + ": " + r.handoff);
  if (!r.copies.empty())
    note(copies, fn + ": " + r.copies);
  if (!r.narrow.empty())
    note(narrow, fn + ": " + r.narrow);
  for (const std::string &p : r.printed)
    if (std::find(printed.begin(), printed.end(), p) == printed.end())
      printed.push_back(p);
  for (const std::string &p : r.printedReads)
    if (std::find(printedReads.begin(), printedReads.end(), p) == printedReads.end())
      printedReads.push_back(p);
  if (formatted)
    for (const std::string &p : r.formatted)
      if (std::find(formatted->begin(), formatted->end(), p) == formatted->end())
        formatted->push_back(p);
  if (r.any && (r.lo < lo || r.hi > hi))
    return true;
  for (const auto &h : r.hiArgs) {
    if (h.first < argv.size() && argv[h.first]) {
      if (h.second < lo || h.second + *argv[h.first] > hi)
        return true;
    } else {
      note(other, fn + ": a length not known at the call");
    }
  }
  for (const ReachSum::Call &c : r.calls) {
    std::vector<std::optional<int64_t>> av;
    for (const auto &m : c.argmap) {
      unsigned k = std::get<0>(m);
      if (av.size() <= k)
        av.resize(k + 1);
      if (std::get<1>(m) == 'c')
        av[k] = std::get<2>(m);
      else if ((size_t)std::get<2>(m) < argv.size())
        av[k] = argv[std::get<2>(m)];
    }
    if (c.off < lo || c.offHi >= hi)
      return true; // the callee receives an address outside the bytes
    std::vector<std::tuple<std::string, int64_t, int64_t>> nested;
    if (seenOutside(c.fn, c.j, lo - c.off, hi - c.offHi, av, depth + 1, other, handoff, copies, narrow, printed,
                    printedReads, lengths ? &nested : nullptr, formatted))
      return true;
    for (const auto &[site, l, h] : nested)
      lengths->push_back({site, l + c.off, h + c.offHi});
  }
  return false;
}

// Whether the C type of member X may hold a pointer (design.md 5). The debug type
// of the variable is followed along X's path (struct members by their byte offset,
// array dimensions one by one); a pointer anywhere in the type below it counts.
// When the debug type cannot be followed (no debug information, a member found by
// no offset, a union on the way), the IR type decides: a pointer, or a union (whose
// IR type shows one of its members only), anywhere in it.
// Types are followed to Engine::kPointerTypeDepth; deeper is taken as holding a
// pointer and counted (params.limits pointer_type_depth, design.md 8).
static bool diHasPointer(const DIType *t, int depth, uint64_t &cut, bool inUnionOnly = false, bool inUnion = false) {
  diNames(t); // below typedefs and qualifiers
  if (t && depth > Engine::kPointerTypeDepth)
    ++cut;
  if (!t || depth > Engine::kPointerTypeDepth)
    return true;
  if (isa<DIBasicType>(t))
    return false;
  if (const auto *D = dyn_cast<DIDerivedType>(t)) {
    unsigned tag = D->getTag();
    if (tag == dwarf::DW_TAG_pointer_type || tag == dwarf::DW_TAG_reference_type ||
        tag == dwarf::DW_TAG_rvalue_reference_type || tag == dwarf::DW_TAG_ptr_to_member_type)
      return !inUnionOnly || inUnion;
    return true; // another derived form: not known
  }
  const auto *C = dyn_cast<DICompositeType>(t);
  if (!C)
    return true;
  switch (C->getTag()) {
  case dwarf::DW_TAG_enumeration_type:
    return false;
  case dwarf::DW_TAG_array_type:
    return diHasPointer(C->getBaseType(), depth + 1, cut, inUnionOnly, inUnion);
  case dwarf::DW_TAG_structure_type:
  case dwarf::DW_TAG_class_type:
  case dwarf::DW_TAG_union_type: {
    bool u = inUnion || C->getTag() == dwarf::DW_TAG_union_type;
    for (const DINode *e : C->getElements())
      if (const auto *D = dyn_cast<DIDerivedType>(e); D && D->getTag() == dwarf::DW_TAG_member &&
                                                       diHasPointer(D->getBaseType(), depth + 1, cut, inUnionOnly, u))
        return true;
    return false;
  }
  default:
    return true;
  }
}

static bool irMayHoldPointer(Type *T, uint64_t &cut, int depth = 0) {
  if (T && depth > Engine::kPointerTypeDepth)
    ++cut;
  if (!T || depth > Engine::kPointerTypeDepth || T->isPtrOrPtrVectorTy())
    return true;
  if (auto *ST = dyn_cast<StructType>(T)) {
    if (ST->hasName() && ST->getName().starts_with("union."))
      return true;
    for (Type *E : ST->elements())
      if (irMayHoldPointer(E, cut, depth + 1))
        return true;
    return false;
  }
  if (auto *AT = dyn_cast<ArrayType>(T))
    return irMayHoldPointer(AT->getElementType(), cut, depth + 1);
  if (auto *VT = dyn_cast<VectorType>(T))
    return irMayHoldPointer(VT->getElementType(), cut, depth + 1);
  return false;
}

bool Engine::memberMayHoldPointer(const Addr &X) { return memberPointerWalk(X, false); }
bool Engine::memberMayHoldPointerInUnion(const Addr &X) { return memberPointerWalk(X, true); }

// (inUnionOnly: only a pointer inside a union counts; a union on X's own path counts as one)
bool Engine::memberPointerWalk(const Addr &X, bool inUnionOnly) {
  const PBase &b = *X.base;
  Type *root = b.kind == PBase::Global ? b.gv->getValueType() : b.kind == PBase::Local ? b.ai->getAllocatedType() : nullptr;
  Type *xt = root ? typeAlong(root, X.path, X.path.size()) : nullptr;
  const DIType *t = root ? diTypeOfBase(b) : nullptr;
  Type *ir = root;
  unsigned dims = 0; // dimensions of a debug array type still to step through
  const DIType *elem = nullptr;
  for (size_t i = 0; i < X.path.size() && t; ++i) {
    const Step &s = X.path[i];
    if (s.kind == Step::Index || s.kind == Step::Any) {
      auto *AT = dyn_cast_or_null<ArrayType>(ir);
      ir = AT ? AT->getElementType() : nullptr;
      if (dims > 0) {
        if (--dims == 0)
          t = elem;
        continue;
      }
      diNames(t);
      const auto *C = dyn_cast_or_null<DICompositeType>(t);
      if (!C || C->getTag() != dwarf::DW_TAG_array_type || C->getElements().size() == 0) {
        t = nullptr;
        break;
      }
      dims = C->getElements().size() - 1;
      elem = C->getBaseType();
      if (dims == 0)
        t = elem;
      continue;
    }
    if (s.kind != Step::Field || dims > 0) {
      t = nullptr;
      break;
    }
    auto *ST = dyn_cast_or_null<StructType>(ir);
    diNames(t);
    const auto *C = dyn_cast_or_null<DICompositeType>(t);
    if (!ST || (unsigned)s.n >= ST->getNumElements() || !C ||
        (C->getTag() != dwarf::DW_TAG_structure_type && C->getTag() != dwarf::DW_TAG_class_type)) {
      t = nullptr;
      break;
    }
    uint64_t off = DL.getStructLayout(ST)->getElementOffset(s.n) * 8;
    const DIType *next = nullptr;
    for (const DINode *e : C->getElements())
      if (const auto *D = dyn_cast<DIDerivedType>(e); D && D->getTag() == dwarf::DW_TAG_member &&
                                                       D->getOffsetInBits() == off && !D->isBitField())
        next = D->getBaseType();
    t = next;
    ir = ST->getElementType(s.n);
  }
  uint64_t &cut = limitHit("pointer_type_depth");
  if (t && dims == 0)
    return diHasPointer(t, 0, cut, inUnionOnly);
  if (t && dims > 0)
    return diHasPointer(elem, 0, cut, inUnionOnly);
  // the IR type shows one member of a union only: a union anywhere may hold a pointer
  return irMayHoldPointer(xt, cut);
}

// Whether a union may lie on the way from the variable obj to its `size` bytes at
// byte `off` (C's type rule, design.md 5): the debug type of the variable is followed
// by byte offset (struct members, array elements) to the cell. A union on the way, a
// debug type that is not there, a member found by no offset or a type that cannot be
// followed counts as a union (the cell is then not taken as declared as a pointer).
// The debug type is used because the IR type of a variable shows one member of a union
// only, and has no name when an initializer sets the union through another member.
bool Engine::unionOnTheWay(const Value *obj, int64_t off, int64_t size) {
  const DIType *t = nullptr;
  if (const auto *GV = dyn_cast<GlobalVariable>(obj)) {
    SmallVector<DIGlobalVariableExpression *, 1> gves;
    GV->getDebugInfo(gves);
    if (gves.size() == 1 && !gves.front()->getExpression()->getFragmentInfo())
      t = gves.front()->getVariable()->getType();
  } else if (const auto *AI = dyn_cast<AllocaInst>(obj)) {
    auto decls = findDbgDeclares(const_cast<AllocaInst *>(AI));
    if (decls.size() == 1 && decls.front()->getVariable() && !decls.front()->getExpression()->getFragmentInfo())
      t = decls.front()->getVariable()->getType();
  }
  // the size of a debug type in bytes, below typedefs and qualifiers (0: not known)
  auto bytes = [](const DIType *x) -> int64_t {
    diNames(x);
    return x ? (int64_t)(x->getSizeInBits() / 8) : 0;
  };
  for (int depth = 0; t; ++depth) {
    if (depth > kPointerTypeDepth) {
      ++limitHit("pointer_type_depth");
      return true;
    }
    diNames(t); // below typedefs and qualifiers
    if (!t || off < 0)
      return true;
    if (isa<DIBasicType>(t))
      return false; // the cell is a scalar member: no union on the way
    if (const auto *D = dyn_cast<DIDerivedType>(t)) {
      unsigned tag = D->getTag();
      return !(tag == dwarf::DW_TAG_pointer_type && off == 0);
    }
    const auto *C = dyn_cast<DICompositeType>(t);
    if (!C)
      return true;
    switch (C->getTag()) {
    case dwarf::DW_TAG_enumeration_type:
      return false;
    case dwarf::DW_TAG_array_type: {
      const DIType *e = C->getBaseType();
      int64_t es = bytes(e);
      if (es <= 0)
        return true;
      off %= es;
      t = e;
      continue;
    }
    case dwarf::DW_TAG_structure_type:
    case dwarf::DW_TAG_class_type: {
      const DIType *next = nullptr;
      for (const DINode *n : C->getElements())
        if (const auto *D = dyn_cast<DIDerivedType>(n); D && D->getTag() == dwarf::DW_TAG_member && !D->isBitField()) {
          int64_t mo = (int64_t)(D->getOffsetInBits() / 8), ms = (int64_t)(D->getSizeInBits() / 8);
          if (ms <= 0)
            ms = bytes(D->getBaseType());
          if (mo <= off && off + size <= mo + ms) {
            next = D->getBaseType();
            off -= mo;
            break;
          }
        }
      if (!next)
        return true;
      t = next;
      continue;
    }
    default:
      return true; // a union, or a form not followed
    }
  }
  return true;
}

// The member X of an object that the address P (an argument `arg` of a call to
// a function of another module) designates, and its size. The objects are the
// variable and the elements of its arrays; X is the member, at the top level of
// the innermost such object, that contains P. When P is the start of an array
// element, X is the member that holds the array (found the same way from the
// array's address). When P is the start of the variable itself (the compiler
// folds the address of a first member into it), the C type the callee's
// parameter points to tells whether P is the first member (a type found at
// offset 0 below the variable's type: X is the variable's first member) or the
// whole variable. `inside`: the call receives a pointer computed by arithmetic
// from P, which stays in X. The callee's code, when the build has it, must not
// be seen to reach outside X. The outcome is recorded (memberUses).
bool Engine::memberOf(const Addr &P0, const CallBase *CB, unsigned arg, const char *use, Addr &X, int64_t &xsize,
                      bool inside, const std::function<bool(const Addr &, int64_t)> *keptIn) {
  // (without a call: the pointer is kept in memory of the module; nothing is recorded)
  MemberUse scratch;
  std::string akey = addrKey(P0) + (inside ? "+inside" : "");
  MemberUse &u = CB ? memberUses[{CB, arg, use, akey}] : scratch;
  u = MemberUse();
  u.akey = akey;
  u.call = CB;
  u.arg = arg;
  u.use = use;
  u.address = P0;
  auto refuse = [&](const char *why) {
    u.applied = false;
    u.why = why;
    return false;
  };
  const PBase &b = *P0.base;
  if (b.kind != PBase::Global && b.kind != PBase::Local)
    return refuse("not an address in a variable of the module");
  Type *root = b.kind == PBase::Global ? b.gv->getValueType() : b.ai->getAllocatedType();
  // a constant address: the path its byte offset gives in the variable's type,
  // without trailing steps of distance 0 (they are what the compiler folds)
  Addr P = P0;
  if (constPath(P0)) {
    if (!cellAt(P0.base, pathOff(P0), P))
      return refuse("address outside its variable");
    P.path = canonPath(P.path);
  } else if (indexOutside(P0)) {
    // a constant index outside its array next to a variable one: the member is not shown
    return refuse("address with a constant index outside its array");
  }
  for (const Step &st : P.path)
    if (st.kind == Step::Offset)
      return refuse("address at a byte distance into its variable");
  std::vector<Step> p = P.path;
  size_t end = p.size(); // the path considered: P itself, or the address of the array P is an element of
  size_t k = end;
  for (int round = 0; k == end; ++round) {
    if (round >= kMemberPathRounds) {
      ++limitHit("member_path_rounds"); // the member is not found: refused below
      break;
    }
    int la = -1;
    for (size_t i = 0; i < end; ++i)
      if (p[i].kind == Step::Index || p[i].kind == Step::Any)
        la = (int)i;
    for (size_t i = la + 1; i < end; ++i)
      if (p[i].kind == Step::Field) {
        k = i;
        break;
      }
    if (k < end)
      break;
    if (la < 0)
      break; // the start of the variable
    if (inside)
      return refuse("pointer computed from the start of an element");
    end = la; // the start of an element: the member that holds the array
    k = end;
  }
  X = Addr();
  X.base = P.base;
  if (k < end) {
    X.path.assign(p.begin(), p.begin() + k + 1);
  } else if (inside) {
    return refuse("pointer computed from the start of the variable");
  } else if (end != p.size()) {
    return refuse("element of an array that is the variable");
  } else {
    // the start of the variable: the callee's parameter type decides
    if (!CB)
      return refuse("start of a variable");
    const Function *G = calleeOf(CB);
    auto bf = G ? buildFns.find(G->getName().str()) : buildFns.end();
    if (bf == buildFns.end())
      return refuse("start of a variable, callee not in the build");
    if (bf->second.ambiguous)
      return refuse("start of a variable, callee defined by more than one module");
    if (arg >= bf->second.params.size() || !bf->second.params[arg])
      return refuse("start of a variable, parameter type not known");
    const ParamType &pt = *bf->second.params[arg];
    const DIType *ot = diTypeOfBase(b);
    if (!ot)
      return refuse("start of a variable, variable type not known");
    std::vector<std::set<std::string>> chain = offsetZeroChain(ot);
    if (chain.empty() || meets(pt.names, chain[0]))
      return refuse("the whole variable is passed");
    bool member = false;
    for (size_t i = 1; i < chain.size(); ++i)
      member |= meets(pt.names, chain[i]);
    if (!member)
      return refuse("start of a variable, parameter type is not a member's type");
    auto *ST = dyn_cast<StructType>(root);
    if (!ST || ST->getNumElements() == 0)
      return refuse("start of a variable, variable has no members");
    Step f;
    f.kind = Step::Field;
    f.n = 0;
    f.delta = 0;
    X.path.push_back(f);
  }
  Type *xt = typeAlong(root, X.path, X.path.size());
  if (!xt || !xt->isSized())
    return refuse("member type not known");
  X.curTy = xt;
  xsize = DL.getTypeAllocSize(xt);
  // P relative to X: [lo, hi) are the bytes of X
  int64_t into = 0;
  bool exact = true;
  for (size_t i = X.path.size(); i < p.size(); ++i) {
    if (p[i].kind == Step::Any)
      exact = false;
    into += p[i].delta;
  }
  // (a pointer computed from the address of X by pointer arithmetic lies somewhere in X)
  int64_t lo = exact && !inside ? -into : -xsize, hi = exact && !inside ? xsize - into : xsize;
  // the fewest bytes of X from the address to X's end: the address at the last place it may have (a variable
  // index at its last element; anywhere in X when that is not known, or for a pointer computed from it)
  int64_t after = 0;
  {
    int64_t far = 0;
    bool known = !inside;
    for (size_t i = X.path.size(); i < p.size() && known; ++i) {
      if (p[i].kind != Step::Any) {
        far += p[i].delta;
        continue;
      }
      known = p[i].count > 0 && p[i].stride > 0;
      if (known)
        far += ((int64_t)p[i].count - 1) * p[i].stride;
    }
    after = known ? xsize - far : 1;
  }
  const Function *G = CB ? calleeOf(CB) : nullptr;
  // Whether X may hold pointers: its C type, or a pointer into the object that the
  // module keeps in X (the escape judgment says). Pointers the callee could read
  // from X are not under the assumption (design.md 5): a callee whose code is not
  // in the build, or that moves the bytes it received out of the summary's sight
  // (copies them out, or hands on a value read from them: `copies`), is not shown
  // to leave them alone.
  auto holdsPointers = [&]() -> std::string {
    if (memberMayHoldPointer(X))
      return "the member's type may hold a pointer";
    if (keptIn && (*keptIn)(X, xsize))
      return "a pointer into the object is kept in the member";
    return "";
  };
  if (G && buildFns.count(G->getName().str())) {
    u.visible = true;
    std::vector<std::optional<int64_t>> argv;
    for (unsigned i = 0; i < CB->arg_size(); ++i) {
      const auto *CI = dyn_cast<ConstantInt>(CB->getArgOperand(i));
      argv.push_back(CI ? std::optional<int64_t>(CI->getSExtValue()) : std::nullopt);
    }
    std::string other, handoff, copies, narrow;
    std::vector<std::string> printed, printedReads;
    std::vector<std::tuple<std::string, int64_t, int64_t>> lengths;
    if (seenOutside(G->getName().str(), arg, lo, hi, argv, 0, other, handoff, copies, narrow, printed, printedReads,
                    &lengths, &u.formatted))
      return refuse("the callee reaches outside the member");
    // copies of a length not known (G2, design.md 5): taken as copies of [0, message size) only when the model
    // says the callee copies as many bytes of the message as its header gives (copies_by_size, these sites)
    // and the message's size field is shown at the call; otherwise the summary is not complete
    if (!lengths.empty()) {
      auto cp = msgSize.copiesBySize.find(G->getName().str());
      std::string why;
      int64_t size = 0;
      bool covered = cp != msgSize.copiesBySize.end() && cp->second.messageArg == arg;
      for (const auto &l : lengths)
        covered &= covered && cp->second.sites.count(std::get<0>(l)) > 0;
      if (!covered)
        why = "copies not given by the model";
      else if (!indexComplete_)
        why = "the size field is judged on the finished index only";
      else if (P0.base && messageSizeShown(CB, P0, size, u.messageSizeBy, why)) {
        for (const auto &[site, l, h] : lengths)
          if (l < lo || h + size > hi)
            return refuse("the callee reaches outside the member");
        u.messageSize = size;
      }
      if (u.messageSize < 0 && other.empty())
        other = G->getName().str() + ": a copy or fill of a length not known (the message size is not shown: " + why + ")";
    }
    u.printed = printed; // conversions to an integer that is only printed, relied on below
    std::string hp = !copies.empty() || !printedReads.empty() ? holdsPointers() : std::string();
    if (!copies.empty() && other.empty() && !hp.empty())
      other = copies + ", and " + hp;
    // a value narrower than a pointer handed on: a pointer's bytes only through a union (C's type rule)
    if (!narrow.empty() && other.empty() && memberMayHoldPointerInUnion(X))
      other = narrow + ", and the member may hold a pointer in a union";
    // values read as integers and only printed are conversions of an address when X
    // may hold one: relied on as such
    if (!hp.empty())
      for (const std::string &p : printedReads)
        if (std::find(u.printed.begin(), u.printed.end(), p) == u.printed.end())
          u.printed.push_back(p);
    // what could not be summarised: by the rule, not applied, or applied over it
    if (!other.empty() && memberUnsummarised != "applied") {
      u.detail = other;
      return refuse("the callee's code is not summarised completely");
    }
    if (!handoff.empty() && memberUnsummarised == "not_applied") {
      u.detail = handoff;
      return refuse("the callee hands the address on");
    }
    u.unsummarised = !other.empty() ? other : handoff;
  } else if (CB) {
    // no code in the build. The model may give the bytes it touches through the argument by a size
    // argument (extent_arg, design.md 5): a size larger than what X has from the address (from the last
    // place the address may have) shows the call reaching outside X, and the assumption is not used. A size
    // not known at the call does not show the call staying in X: not used either (a question for the PI).
    if (auto spec = G ? apis.find(G->getName().str()) : apis.end(); spec != apis.end())
      for (const ApiArg &a : spec->second.args) {
        if (a.index != arg || a.extentArg < 0)
          continue;
        const auto *S = (unsigned)a.extentArg < CB->arg_size() ? dyn_cast<ConstantInt>(CB->getArgOperand(a.extentArg))
                                                              : nullptr;
        if (!S)
          return refuse("the size the callee touches is not known at the call");
        // compared as an unsigned size (a size_t argument)
        if (S->getValue().getActiveBits() > 63 || (int64_t)S->getZExtValue() > after)
          return refuse("the size the callee touches is larger than the member");
      }
    // nothing shows what it does with pointers X holds
    std::string hp = holdsPointers();
    if (!hp.empty()) {
      if (memberUnsummarised != "applied") {
        u.detail = hp;
        return refuse("the member may hold pointers and the callee's code is not in the build");
      }
      u.unsummarised = hp;
    }
  }
  u.applied = true;
  u.member = X;
  u.bytes = xsize;
  return true;
}

} // namespace resdep
