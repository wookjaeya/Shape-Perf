// The build's own symbol information (design.md 3.12): the external symbols a
// module defines and the ones it references, and, read back for one module,
// the external definitions of that module that no other module of the build
// defines or references (the closed world).
#include "engine.h"

#include "llvm/Analysis/ValueTracking.h"
#include "llvm/BinaryFormat/Dwarf.h"
#include "llvm/IR/Constants.h"
#include "llvm/IR/DebugInfo.h"
#include "llvm/IR/DebugInfoMetadata.h"
#include "llvm/IR/GlobalAlias.h"
#include "llvm/IR/InstIterator.h"
#include "llvm/IR/IntrinsicInst.h"
#include "llvm/ADT/StringExtras.h"
#include "llvm/IR/GetElementPtrTypeIterator.h"
#include "llvm/IR/Operator.h"
#include "llvm/Support/JSON.h"
#include "llvm/Support/MemoryBuffer.h"
#include "llvm/TargetParser/Triple.h"

using namespace llvm;

namespace resdep {

static void putNames(std::string &o, const char *key, const std::set<std::string> &names) {
  o += std::string("\"") + key + "\":[";
  bool first = true;
  for (const std::string &n : names) {
    if (!first)
      o += ",";
    first = false;
    jsonStr(o, n);
  }
  o += "]";
}

// ---------------------------------------------------------------- types and reach of parameters
//
// For the member-extent assumption (design.md 5): the C type a function's
// pointer parameter points to (from the debug information of its definition),
// and the bytes the function can be seen to access through that parameter,
// relative to the address it receives. Only accesses at constant distances are
// collected; an access the extractor cannot place is not collected (it shows
// nothing).

// The names a type goes by (typedef names, the tag of a struct, union or enum)
// and the type below typedefs and qualifiers.
std::set<std::string> diNames(const DIType *&t) {
  std::set<std::string> names;
  for (int i = 0; t; ++i) {
    const auto *D = dyn_cast<DIDerivedType>(t);
    if (!D)
      break;
    unsigned tag = D->getTag();
    if (tag != dwarf::DW_TAG_typedef && tag != dwarf::DW_TAG_const_type && tag != dwarf::DW_TAG_volatile_type &&
        tag != dwarf::DW_TAG_restrict_type && tag != dwarf::DW_TAG_atomic_type)
      break;
    if (i >= Engine::kTypedefDepth) {
      ++limitHit("typedef_depth"); // the names below are not listed: a type there does not match
      break;
    }
    if (tag == dwarf::DW_TAG_typedef && !D->getName().empty())
      names.insert(D->getName().str());
    t = D->getBaseType();
  }
  if (const auto *C = dyn_cast_or_null<DICompositeType>(t))
    if (!C->getName().empty())
      names.insert(C->getName().str());
  if (const auto *B = dyn_cast_or_null<DIBasicType>(t))
    names.insert(B->getName().str());
  return names;
}

// The size in bytes of a debug type, below typedefs and qualifiers (0: not known).
static int64_t diBytes(const DIType *t) {
  diNames(t);
  return t ? (int64_t)(t->getSizeInBits() / 8) : 0;
}

// The debug type of the object the pointer P points into and P's byte distance from its
// start, before the passes (at -O0 every pointer is read from a variable or a member, whose
// debug type is known): a global or a local (the type of its variable), a step of a GEP from
// one (its constant part; a variable index steps by whole elements, which leaves the place in
// the element as it is when the step is a multiple of the object's size or indexes an array
// inside it), or a pointer read from a cell whose debug type is a pointer (what it points
// to). nullptr: not known.
static const DIType *diObjectOf(const Value *P, const DataLayout &DL, int64_t &off, int depth) {
  if (depth > Engine::kPointerTypeDepth)
    return nullptr;
  if (const auto *O = dyn_cast<Operator>(P);
      O && (O->getOpcode() == Instruction::BitCast || O->getOpcode() == Instruction::AddrSpaceCast))
    return diObjectOf(O->getOperand(0), DL, off, depth + 1);
  if (const auto *GV = dyn_cast<GlobalVariable>(P)) {
    SmallVector<DIGlobalVariableExpression *, 1> gves;
    GV->getDebugInfo(gves);
    if (gves.size() != 1 || gves.front()->getExpression()->getFragmentInfo())
      return nullptr;
    off = 0;
    return gves.front()->getVariable()->getType();
  }
  if (const auto *AI = dyn_cast<AllocaInst>(P)) {
    auto decls = findDbgDeclares(const_cast<AllocaInst *>(AI));
    if (decls.size() != 1 || !decls.front()->getVariable() || decls.front()->getExpression()->getFragmentInfo())
      return nullptr;
    off = 0;
    return decls.front()->getVariable()->getType();
  }
  if (const auto *G = dyn_cast<GEPOperator>(P)) {
    int64_t o = 0;
    const DIType *t = diObjectOf(G->getPointerOperand(), DL, o, depth + 1);
    if (!t)
      return nullptr;
    int64_t whole = diBytes(t);
    bool first = true;
    for (gep_type_iterator GTI = gep_type_begin(G), E = gep_type_end(G); GTI != E; ++GTI, first = false) {
      const Value *Idx = GTI.getOperand();
      if (StructType *ST = GTI.getStructTypeOrNull()) {
        const auto *FI = dyn_cast<ConstantInt>(Idx);
        if (!FI)
          return nullptr; // (a vector of indices)
        o += (int64_t)DL.getStructLayout(ST)->getElementOffset(FI->getZExtValue());
        continue;
      }
      int64_t stride = (int64_t)GTI.getSequentialElementStride(DL).getFixedValue();
      if (const auto *CI = dyn_cast<ConstantInt>(Idx)) {
        o += CI->getSExtValue() * stride;
        continue;
      }
      // a variable index: whole objects (the first index), or the elements of an array inside it
      if (first && (whole <= 0 || stride % whole != 0))
        return nullptr;
    }
    off = o;
    return t;
  }
  if (const auto *LI = dyn_cast<LoadInst>(P)) {
    int64_t o = 0;
    const DIType *t = diObjectOf(LI->getPointerOperand(), DL, o, depth + 1);
    // the cell the pointer is read from: follow the type to the member at o
    for (int d = 0; t && d < Engine::kPointerTypeDepth; ++d) {
      diNames(t);
      if (const auto *D = dyn_cast_or_null<DIDerivedType>(t)) {
        if (D->getTag() != dwarf::DW_TAG_pointer_type || o != 0)
          return nullptr;
        off = 0;
        return D->getBaseType();
      }
      const auto *C = dyn_cast_or_null<DICompositeType>(t);
      if (!C)
        return nullptr;
      if (C->getTag() == dwarf::DW_TAG_array_type) {
        int64_t es = diBytes(C->getBaseType());
        if (es <= 0)
          return nullptr;
        o %= es;
        t = C->getBaseType();
        continue;
      }
      if (C->getTag() != dwarf::DW_TAG_structure_type && C->getTag() != dwarf::DW_TAG_class_type)
        return nullptr; // a union: which member holds the pointer is not known
      const DIType *next = nullptr;
      for (const DINode *n : C->getElements())
        if (const auto *M = dyn_cast<DIDerivedType>(n); M && M->getTag() == dwarf::DW_TAG_member && !M->isBitField()) {
          int64_t mo = (int64_t)(M->getOffsetInBits() / 8), ms = diBytes(M->getBaseType());
          if (mo <= o && o < mo + ms) {
            next = M->getBaseType();
            o -= mo;
            break;
          }
        }
      t = next;
    }
    return nullptr;
  }
  return nullptr;
}

// Whether `size` bytes at byte `off` of an object of debug type t overlap a bit-field.
static bool diBitFieldAt(const DIType *t, int64_t off, int64_t size, int depth) {
  if (depth > Engine::kPointerTypeDepth || size <= 0)
    return false;
  diNames(t);
  const auto *C = dyn_cast_or_null<DICompositeType>(t);
  if (!C)
    return false;
  if (C->getTag() == dwarf::DW_TAG_array_type) {
    int64_t es = diBytes(C->getBaseType());
    if (es <= 0)
      return false;
    off = ((off % es) + es) % es;
    return diBitFieldAt(C->getBaseType(), off, std::min(size, es - off), depth + 1) ||
           (off + size > es && diBitFieldAt(C->getBaseType(), 0, size - (es - off), depth + 1));
  }
  if (C->getTag() != dwarf::DW_TAG_structure_type && C->getTag() != dwarf::DW_TAG_class_type &&
      C->getTag() != dwarf::DW_TAG_union_type)
    return false;
  for (const DINode *n : C->getElements()) {
    const auto *M = dyn_cast<DIDerivedType>(n);
    if (!M || M->getTag() != dwarf::DW_TAG_member)
      continue;
    int64_t bo = (int64_t)M->getOffsetInBits();
    if (M->isBitField()) {
      if (bo < (off + size) * 8 && off * 8 < bo + (int64_t)M->getSizeInBits())
        return true;
      continue;
    }
    int64_t mo = bo / 8, ms = diBytes(M->getBaseType());
    if (ms <= 0 || !(mo < off + size && off < mo + ms))
      continue;
    int64_t lo = std::max(off, mo), hi = std::min(off + size, mo + ms);
    if (diBitFieldAt(M->getBaseType(), lo - mo, hi - lo, depth + 1))
      return true;
  }
  return false;
}

// Whether the load LI reads (part of) the storage unit of a bit-field, by the debug type of
// what it reads through (diObjectOf). Run before the passes, which turn the variables a
// pointer is read from into values.
bool bitFieldStorageRead(const LoadInst *LI) {
  const DataLayout &DL = LI->getModule()->getDataLayout();
  int64_t off = 0;
  const DIType *t = diObjectOf(LI->getPointerOperand(), DL, off, 0);
  return t && diBitFieldAt(t, off, (int64_t)DL.getTypeStoreSize(LI->getType()), 0);
}

namespace {
struct LibSize {
  const char *name;
  int ptrA, ptrB, size; // pointer arguments and the length argument
};
const LibSize kLibSizes[] = {
    {"memcpy", 0, 1, 2},  {"memmove", 0, 1, 2}, {"memset", 0, -1, 2}, {"memcmp", 0, 1, 2},
    {"strncpy", 0, 1, 2}, {"strnlen", 0, -1, 1}, {"strncmp", 0, 1, 2}, {"bzero", 0, -1, 1},
};

// C library functions that return NULL or a pointer into their first argument:
// the returned pointer lies within `len` bytes of it (len: the length argument,
// or -1 when the extent is that of a string, not known here).
struct LibInto {
  const char *name;
  int len;
};
const LibInto kLibInto[] = {{"memchr", 2}, {"memrchr", 2}, {"strchr", -1}, {"strrchr", -1},
                            {"strstr", -1}, {"strpbrk", -1}, {"strchrnul", -1}};

// Limits of a summary (recorded in the symbol list, design.md 8): values visited
// per summary, ranges a pointer may widen to, depth of calls followed. A summary
// that meets one is incomplete.
constexpr size_t kReachValues = 4096;
constexpr int kReachWiden = 2;
// 128: the most calls one summary of the development build or of the held-out C1 builds has is 89. At 64, two
// summaries of the development build and three of the C1 build before the fix were cut; at 128 none is, and the
// facts and outputs are the same (design.md 8)
constexpr size_t kReachCalls = 128;
constexpr size_t kStringConstants = 65536; // constants visited per initializer by the scan for names written as strings

struct Reach {
  bool any = false;
  int64_t lo = 0, hi = 0;
  std::vector<std::pair<unsigned, int64_t>> hiArgs; // [off, off + argument k)
  struct Call {
    std::string fn;
    unsigned j;
    int64_t off, offHi; // the callee receives the address plus a distance in [off, offHi]
    std::vector<std::tuple<unsigned, char, int64_t>> argmap; // k, 'c' constant v | 'p' parameter v
  };
  std::vector<Call> calls;
  // false: the function does something with the pointer the summary cannot place
  // (stores it as a value, converts it to an integer, returns it, moves it by a
  // distance not known, passes it through a pointer or as a variable argument, ...)
  bool complete = true;
  std::string why;
  // the pointer is handed on whole (stored as a value, returned, passed through a
  // pointer or as a variable argument): the code that gets it later is not seen
  std::string handoff;
  // the received bytes leave the summary's sight: they are copied out (the source of
  // a copy), or a value read from them that is not a pointer (an integer, the bytes
  // of a pointer read as an integer) is handed on (stored, passed, returned, used as
  // an index). Pointers among them may be followed later by code the summary does
  // not see; whether that matters depends on whether the member may hold pointers
  // (judged at the call)
  std::string copies;
  // a value narrower than a pointer (an integer of 16 bits or more, a floating value) read
  // from the received bytes is handed on: by C's type rule it holds no pointer's bytes
  // unless the member holds a pointer in a union (judged at the call, design.md 5)
  std::string narrow;
  // conversions of the pointer to an integer whose value is only printed (design.md 5):
  // "file:line printer", in the order met
  std::vector<std::string> printed;
  // conversions to an integer formatted into a buffer that is only printed (G3,
  // design.md 5): "file:line formatter", in the order met
  std::vector<std::string> formatted;
  // conversions to an integer that a printing function gets but that are not taken
  // as only printed, because of the format: "file:line printer: why"
  std::vector<std::string> printRefused;
  // values read from the received bytes as integers that are only printed: "file:line
  // printer" of the read. They are the bytes of an address only when the received
  // bytes hold one, which the call decides (design.md 5)
  std::vector<std::string> printedReads;
  // external functions of the module whose code this summary used (a definition
  // elsewhere in the build would replace it; the consumer checks, design.md 3.12)
  std::set<std::string> follows;
  // G2 (design.md 5): the received pointer, at a constant distance `dist` from the
  // received address, stored as a value at a constant offset `d` from what parameter
  // k points to (the caller decides: its own stack object, or its own parameter);
  // returned at a constant distance; copies out of the received bytes whose length is
  // not known (the site, and the distance range of the source)
  std::vector<std::tuple<unsigned, int64_t, int64_t>> stores; // k, d, dist
  std::set<int64_t> returnsAt;
  std::vector<std::tuple<std::string, int64_t, int64_t>> lengths;
  uint64_t keptInLocals = 0; // cells of the function's own stack objects that keep the received pointer
  bool completeButLengths = false; // (written out) complete but for the copies in `lengths`
  // the limit that made the summary incomplete (design.md 8), its own or a callee's: reach_values,
  // reach_widen, reach_calls, pointer_type_depth; empty when the summary is complete or stopped for
  // another reason. A summary cut by reach_widen, or one that takes in the range of a callee's summary so
  // cut (addCallee), has lo and hi that depend on the limit (rangePartial).
  std::string limit;
  bool rangePartial = false;
  void incomplete(const std::string &w, const std::string &lim = std::string()) {
    if (complete) {
      complete = false;
      why = w;
      limit = lim;
    }
  }
  void handOff(const std::string &w) {
    if (handoff.empty())
      handoff = w;
  }
  void access(int64_t a, int64_t b) {
    if (!any) {
      lo = a;
      hi = b;
      any = true;
      return;
    }
    lo = std::min(lo, a);
    hi = std::max(hi, b);
  }
};

struct ReachCtx {
  const DataLayout &DL;
  std::map<std::pair<const Function *, unsigned>, Reach> memo;
  std::set<std::pair<const Function *, unsigned>> stack;
  // message and log printing functions of the model: name -> index of the format
  // argument; the arguments after it are only formatted (design.md 5)
  const std::map<std::string, unsigned> *printers = nullptr;
  // functions that format into a buffer and functions that only read strings (G3)
  const PrintModel *pm = nullptr;
  uint64_t typeDepthHits = 0; // types cut at Engine::kPointerTypeDepth
  // the limit behind the last "summary limit reached" a helper returned; summaries cut directly by each limit
  mutable std::string lastLimit;
  std::map<std::string, uint64_t> cuts;
};

Reach reachOf(ReachCtx &cx, const Function &F, unsigned idx);

// Add the reach of a callee's parameter, met with the pointer at a distance in
// [lo, hi] and with the call's arguments.
void addCallee(Reach &r, const Function &F, const CallBase *CB, const Reach &c, int64_t lo, int64_t hi) {
  if (!c.complete)
    r.incomplete(c.why, c.limit);
  // the callee's lo and hi depend on a limit: so do the caller's, which take them in (and the callee's walk
  // stopped before it saw every use)
  if (c.rangePartial)
    r.rangePartial = true;
  if (!c.handoff.empty())
    r.handOff(c.handoff);
  if (!c.copies.empty() && r.copies.empty())
    r.copies = c.copies;
  if (!c.narrow.empty() && r.narrow.empty())
    r.narrow = c.narrow;
  for (const std::string &p : c.printed)
    if (std::find(r.printed.begin(), r.printed.end(), p) == r.printed.end())
      r.printed.push_back(p);
  for (const std::string &p : c.printRefused)
    if (std::find(r.printRefused.begin(), r.printRefused.end(), p) == r.printRefused.end())
      r.printRefused.push_back(p);
  for (const std::string &p : c.formatted)
    if (std::find(r.formatted.begin(), r.formatted.end(), p) == r.formatted.end())
      r.formatted.push_back(p);
  for (const std::string &p : c.printedReads)
    if (std::find(r.printedReads.begin(), r.printedReads.end(), p) == r.printedReads.end())
      r.printedReads.push_back(p);
  r.follows.insert(c.follows.begin(), c.follows.end());
  for (const auto &[site, l, h] : c.lengths)
    if (std::find(r.lengths.begin(), r.lengths.end(), std::make_tuple(site, lo + l, hi + h)) == r.lengths.end())
      r.lengths.push_back({site, lo + l, hi + h});
  r.keptInLocals += c.keptInLocals;
  if (c.any)
    r.access(lo + c.lo, hi + c.hi);
  auto argOf = [&](unsigned k, char &kind, int64_t &v) {
    if (k >= CB->arg_size())
      return false;
    const Value *A = CB->getArgOperand(k);
    if (const auto *CI = dyn_cast<ConstantInt>(A)) {
      kind = 'c';
      v = CI->getSExtValue();
      return true;
    }
    if (const auto *P = dyn_cast<Argument>(A); P && P->getParent() == &F) {
      kind = 'p';
      v = P->getArgNo();
      return true;
    }
    return false;
  };
  for (const auto &h : c.hiArgs) {
    char kind;
    int64_t v;
    if (!argOf(h.first, kind, v)) {
      r.incomplete("a length that is not known");
      continue;
    }
    if (kind == 'c')
      r.access(lo + h.second, hi + h.second + v);
    else if (lo == hi)
      r.hiArgs.push_back({(unsigned)v, lo + h.second});
    else
      r.incomplete("a length argument at a distance not known");
  }
  for (const Reach::Call &k : c.calls) {
    Reach::Call n = k;
    n.off += lo;
    n.offHi += hi;
    n.argmap.clear();
    for (const auto &m : k.argmap) {
      if (std::get<1>(m) == 'c') {
        n.argmap.push_back(m);
        continue;
      }
      char kind;
      int64_t v;
      if (argOf((unsigned)std::get<2>(m), kind, v))
        n.argmap.push_back({std::get<0>(m), kind, v});
    }
    r.calls.push_back(std::move(n));
  }
}

// The distance range a GEP adds: constant indexes add their distance, a variable
// index into an array of known length adds 0 .. (length - 1) elements (C keeps an
// index inside its array). false: a variable distance from the pointer itself, or
// into an array of unknown length.
bool gepRange(const DataLayout &DL, const GEPOperator *G, int64_t &lo, int64_t &hi) {
  Type *cur = nullptr; // the aggregate the index selects in (none for the first index: the pointer)
  for (auto GTI = gep_type_begin(G), E = gep_type_end(G); GTI != E; cur = GTI.getIndexedType(), ++GTI) {
    const Value *Idx = GTI.getOperand();
    if (StructType *ST = GTI.getStructTypeOrNull()) {
      const auto *CI = dyn_cast<ConstantInt>(Idx);
      if (!CI)
        return false;
      int64_t d = DL.getStructLayout(ST)->getElementOffset(CI->getZExtValue());
      lo += d;
      hi += d;
      continue;
    }
    Type *ET = GTI.getIndexedType();
    if (!ET->isSized())
      return false;
    int64_t es = DL.getTypeAllocSize(ET);
    if (const auto *CI = dyn_cast<ConstantInt>(Idx)) {
      lo += CI->getSExtValue() * es;
      hi += CI->getSExtValue() * es;
      continue;
    }
    auto *AT = dyn_cast_or_null<ArrayType>(cur);
    if (!AT || AT->getNumElements() == 0)
      return false;
    hi += (int64_t)(AT->getNumElements() - 1) * es;
  }
  return true;
}

// Whether every value V can take is derived from the parameter P: P itself, an
// offset or cast of such a value, or a phi or select all of whose incoming values
// are (a value already met counts: a cycle brings in no other value). Anything
// else (a load, a call, another object) may be a pointer from outside, so a
// distance from it carries an address. Beyond the limit it is not shown.
static bool onlyFromParam(const Value *V, const Argument *P, std::set<const Value *> &met) {
  if (V == P || met.count(V))
    return true;
  if (met.size() >= kReachValues)
    return false;
  met.insert(V);
  if (const auto *G = dyn_cast<GEPOperator>(V))
    return onlyFromParam(G->getPointerOperand(), P, met);
  if (isa<BitCastOperator>(V) || isa<AddrSpaceCastInst>(V) || isa<FreezeInst>(V))
    return onlyFromParam(cast<User>(V)->getOperand(0), P, met);
  if (const auto *SL = dyn_cast<SelectInst>(V))
    return onlyFromParam(SL->getTrueValue(), P, met) && onlyFromParam(SL->getFalseValue(), P, met);
  if (const auto *PN = dyn_cast<PHINode>(V)) {
    for (const Value *In : PN->incoming_values())
      if (!onlyFromParam(In, P, met))
        return false;
    return true;
  }
  return false;
}

// The arguments a printf-like format takes, in order: the conversion character
// ('*' for a width or precision the argument gives) and the kind of value it takes:
// 'i' an integer (d i o u x X c, and '*'), 'p' a pointer (s p n), 'f' a double
// (f F e E g G a A), 'L' a long double (those with L). false when the format is
// not read: a positional argument, a conversion cut short, or a character that is
// not a conversion of C (%m, for one, takes no argument), since the arguments
// after it could not be matched to their conversions.
struct FormatArg {
  char conv, kind;
};
static bool formatArgs(StringRef fmt, std::vector<FormatArg> &out) {
  for (size_t i = 0; i < fmt.size(); ++i) {
    if (fmt[i] != '%')
      continue;
    if (++i >= fmt.size())
      return false;
    if (fmt[i] == '%')
      continue;
    auto digits = [&]() {
      while (i < fmt.size() && isDigit(fmt[i]))
        ++i;
    };
    size_t start = i;
    digits();
    if (i < fmt.size() && fmt[i] == '$')
      return false; // a positional argument
    i = start;
    while (i < fmt.size() && StringRef("-+ #0'").contains(fmt[i]))
      ++i;
    if (i < fmt.size() && fmt[i] == '*') {
      out.push_back({'*', 'i'});
      ++i;
    } else {
      digits();
    }
    if (i < fmt.size() && fmt[i] == '.') {
      ++i;
      if (i < fmt.size() && fmt[i] == '*') {
        out.push_back({'*', 'i'});
        ++i;
      } else {
        digits();
      }
    }
    bool longDouble = false;
    while (i < fmt.size() && StringRef("hlLqjzt").contains(fmt[i]))
      longDouble |= fmt[i++] == 'L';
    if (i >= fmt.size())
      return false;
    char c = fmt[i];
    if (StringRef("diouxXc").contains(c))
      out.push_back({c, 'i'});
    else if (StringRef("spn").contains(c))
      out.push_back({c, 'p'});
    else if (StringRef("fFeEgGaA").contains(c))
      out.push_back({c, longDouble ? 'L' : 'f'});
    else
      return false;
  }
  return true;
}

// The IR type of C's long double on the module's target, as clang lays it out: the
// x87 80-bit type on x86 GNU/Linux targets (the development target). nullptr on any
// other target: the type is not read here, and a long double conversion then matches
// no argument. A build that changes the layout with -mlong-double-64 or
// -mlong-double-128 is not recognised (design.md 3.10, known gaps).
static Type *longDoubleType(const Module &M) {
  Triple T(M.getTargetTriple());
  if (!T.isX86() || !T.isOSLinux() || !T.isGNUEnvironment())
    return nullptr;
  return Type::getX86_FP80Ty(M.getContext());
}

// Whether a value of type T is of the kind a conversion takes (formatArgs). A long
// double conversion takes the target's long double only: another floating type
// (__float128, _Float16) is passed in another way, so the arguments after it would
// not be the ones the conversions read.
static bool kindOf(const Module &M, Type *T, char kind) {
  switch (kind) {
  case 'i':
    return T->isIntegerTy();
  case 'p':
    return T->isPointerTy();
  case 'f':
    return T->isDoubleTy();
  default: {
    Type *LD = longDoubleType(M);
    return LD && T == LD;
  }
  }
}

// How a direct call to a message or log printing function of the model uses V.
// 1: every argument that is V is a variable argument after the format, the format
// (a constant string) is read, every variable argument is of the kind its
// conversion takes and there is one for each conversion (so each argument is
// formatted by its own conversion), and V's conversion is an integer conversion,
// %c, or a width or precision: only its value is formatted. 0: the callee is not
// such a function (a function of the module's own with the same name is not), or
// V is the format or an argument before it. -1: a printing function, but the format
// is not read, does not match its arguments, or formats V by another conversion
// (%s reads through it, %n writes through it); `why` says which.
static const Value *constBaseIn(const DataLayout &DL, const Function &F, const Value *P, int64_t &off);

// The format checks of a call whose format is argument fmt (fixed is the number of fixed parameters):
// 1 when every argument that is V is a variable argument after the format, formatted
// by an integer conversion (d i o u x X c, a width or precision), the format is a
// constant string that is read, every variable argument is of the kind its conversion
// takes, none is passed in memory, and there is one for each conversion; else -1 and
// `why`; 0 when V is the format or an argument before it.
static int formatChecks(const ReachCtx &cx, const CallBase *CB, const Value *V, unsigned fmt, std::string &why) {
  unsigned fixed = CB->getFunctionType()->getNumParams();
  for (unsigned i = 0; i < CB->arg_size(); ++i)
    if (CB->getArgOperand(i) == V && (i <= fmt || i < fixed))
      return 0; // the format or an argument before it
  StringRef fs;
  std::vector<FormatArg> fa;
  // the format is the last fixed parameter (check_model.py checks the model's index)
  if (fixed == 0 || fmt + 1 != fixed || !getConstantStringInfo(CB->getArgOperand(fixed - 1), fs) ||
      !formatArgs(fs, fa)) {
    why = "a format that is not read";
    return -1;
  }
  for (unsigned i = fixed; i < CB->arg_size(); ++i) {
    if (CB->getArgOperand(i) != V)
      continue;
    if (i - fixed >= fa.size()) {
      why = "a format that is not read"; // no conversion for it
      return -1;
    }
    char c = fa[i - fixed].conv;
    if (!StringRef("diouxXc*").contains(c)) {
      why = std::string("%") + c;
      return -1;
    }
  }
  // a variable argument passed in memory (byval, byref, inalloca, preallocated: a structure
  // passed by value) is not one of the kinds a conversion takes; where the callee reads the
  // arguments after it from is not shown (a verifier found %ln taking the address after a
  // 24-byte structure)
  for (unsigned i = fixed; i < CB->arg_size(); ++i)
    if (CB->paramHasAttr(i, Attribute::ByVal) || CB->paramHasAttr(i, Attribute::ByRef) ||
        CB->paramHasAttr(i, Attribute::InAlloca) || CB->paramHasAttr(i, Attribute::Preallocated)) {
      why = "an argument passed in memory";
      return -1;
    }
  bool match = fa.size() <= CB->arg_size() - fixed;
  for (unsigned k = 0; match && k < fa.size(); ++k)
    match = kindOf(*CB->getModule(), CB->getArgOperand(fixed + k)->getType(), fa[k].kind);
  if (!match) {
    why = "a format that does not match its arguments";
    return -1;
  }
  return 1;
}

static int printCall(const ReachCtx &cx, const CallBase *CB, const Value *V, std::string &printer, std::string &why) {
  const Function *G = dyn_cast<Function>(CB->getCalledOperand());
  if (!G || !cx.printers || G->hasLocalLinkage())
    return 0;
  auto pf = cx.printers->find(G->getName().str());
  if (pf == cx.printers->end() || !CB->getFunctionType()->isVarArg())
    return 0;
  int r = formatChecks(cx, CB, V, pf->second, why);
  if (r != 0)
    printer = pf->first;
  return r;
}

// Whether a buffer (a stack object of the function that calls a format function of
// the model with it as destination) is only printed (G3, design.md 5): the address
// of the object and pointers derived from it by offsets and casts are used only as
// the destination of such calls, as the pointer of a plain store (written, not read),
// as a variable argument of a printing function of the model formatted by %s, or as
// an argument of a function that only reads strings (read_only_functions). Any other
// use (a read, a copy out, another call, a store of the address, a conversion, ...)
// may read the text and is refused (`why`).
static bool bufferOnlyPrinted(const ReachCtx &cx, const AllocaInst *A, std::string &why) {
  std::vector<const Value *> work{A};
  std::set<const Value *> seen;
  while (!work.empty()) {
    const Value *P = work.back();
    work.pop_back();
    if (!seen.insert(P).second)
      continue;
    if (seen.size() > kReachValues) {
      why = "a buffer whose uses are not followed (summary limit)";
      return false;
    }
    for (const User *U : P->users()) {
      if (isa<GEPOperator>(U) || isa<BitCastOperator>(U) || isa<AddrSpaceCastInst>(U)) {
        work.push_back(U);
        continue;
      }
      if (isa<DbgInfoIntrinsic>(U) || (isa<IntrinsicInst>(U) && cast<IntrinsicInst>(U)->isLifetimeStartOrEnd()))
        continue;
      if (const auto *SI = dyn_cast<StoreInst>(U); SI && SI->getPointerOperand() == P && SI->getValueOperand() != P)
        continue; // written
      if (const auto *MS = dyn_cast<MemSetInst>(U); MS && MS->getRawDest() == P)
        continue; // written
      const auto *CB = dyn_cast<CallBase>(U);
      const Function *G = CB ? dyn_cast<Function>(CB->getCalledOperand()->stripPointerCasts()) : nullptr;
      if (!G || G->hasLocalLinkage() || CB->getCalledOperand() == P) {
        why = "a buffer that is read otherwise";
        return false;
      }
      std::string name = G->getName().str();
      for (unsigned i = 0; i < CB->arg_size(); ++i) {
        if (CB->getArgOperand(i) != P)
          continue;
        auto ff = cx.pm->formatters.find(name);
        if (ff != cx.pm->formatters.end() && i == ff->second.first)
          continue; // the destination of a format function: written
        auto ro = cx.pm->readOnly.find(name);
        if (ro != cx.pm->readOnly.end() && ro->second.count(i))
          continue; // only read by a function that keeps nothing
        auto pf = cx.printers ? cx.printers->find(name) : cx.printers->end();
        if (cx.printers && pf != cx.printers->end() && CB->getFunctionType()->isVarArg()) {
          // a variable argument of a printing function formatted by %s: the text is printed
          unsigned fixed = CB->getFunctionType()->getNumParams();
          StringRef fs;
          std::vector<FormatArg> fa;
          if (i >= fixed && fixed == pf->second + 1 && getConstantStringInfo(CB->getArgOperand(fixed - 1), fs) &&
              formatArgs(fs, fa) && i - fixed < fa.size() && fa[i - fixed].conv == 's') {
            std::string w;
            bool memoryArgs = false;
            for (unsigned k = fixed; k < CB->arg_size(); ++k)
              memoryArgs |= CB->paramHasAttr(k, Attribute::ByVal) || CB->paramHasAttr(k, Attribute::ByRef) ||
                            CB->paramHasAttr(k, Attribute::InAlloca) || CB->paramHasAttr(k, Attribute::Preallocated);
            bool match = !memoryArgs && fa.size() <= CB->arg_size() - fixed;
            for (unsigned k = 0; match && k < fa.size(); ++k)
              match = kindOf(*CB->getModule(), CB->getArgOperand(fixed + k)->getType(), fa[k].kind);
            if (match)
              continue;
          }
        }
        why = "a buffer that is given to " + name;
        return false;
      }
    }
  }
  return true;
}

// How a direct call to a format function of the model (format_functions: snprintf)
// uses V (G3, design.md 5): 1 when V is formatted by an integer conversion (the
// format checks above) into a destination that is a stack object of the calling
// function and is only printed (bufferOnlyPrinted): the conversion reaches no memory
// but that buffer. 0: not such a call (or V is the format, an argument before it, or
// the destination). -1: refused (`why`), also when the destination is not a stack
// object of the calling function (a parameter, a global, ...).
static int formatCall(const ReachCtx &cx, const CallBase *CB, const Value *V, std::string &fn, std::string &why) {
  const Function *G = dyn_cast<Function>(CB->getCalledOperand());
  if (!G || !cx.pm || G->hasLocalLinkage() || !CB->getFunctionType()->isVarArg())
    return 0;
  auto ff = cx.pm->formatters.find(G->getName().str());
  if (ff == cx.pm->formatters.end())
    return 0;
  fn = ff->first;
  int r = formatChecks(cx, CB, V, ff->second.second, why);
  if (r <= 0)
    return r;
  int64_t off = 0;
  const Function &F = *CB->getFunction();
  const Value *D = ff->second.first < CB->arg_size() ? CB->getArgOperand(ff->second.first) : nullptr;
  const auto *A = D ? dyn_cast_or_null<AllocaInst>(constBaseIn(cx.DL, F, D, off)) : nullptr;
  if (!A) {
    why = "a buffer that is not a stack object of the function";
    return -1;
  }
  return bufferOnlyPrinted(cx, A, why) ? 1 : -1;
}

// Whether the integer an address was converted to (the PtrToInt instruction I) is
// used only as a formatted argument of a message or log printing function of the
// model: every use of it, and of every value derived from it by a cast, a phi or a
// select, is a variable argument after the format of a direct call to such a
// function, formatted as an integer (printCall). Then the conversion touches no
// memory (design.md 5): the call sites are added to `sites` ("file:line printer"
// of the conversion). Any other use (a store, a comparison, arithmetic, a return,
// another call, a call through a pointer, a select's condition) is not. Returns ""
// when accepted, else what the summary records: "converted to an integer", or
// "converted to an integer printed with <why>" (the site is added to `refused`),
// or the summary limit.
static std::string printOnly(const ReachCtx &cx, const Instruction *I, std::vector<std::string> &sites,
                             std::vector<std::string> &refused, std::vector<std::string> &formatted) {
  const std::string no = "converted to an integer";
  if ((!cx.printers || cx.printers->empty()) && (!cx.pm || cx.pm->formatters.empty()))
    return no;
  std::set<std::string> foundFmt;
  std::vector<const Value *> work{I};
  std::set<const Value *> seen;
  std::set<std::string> found;
  std::string where;
  if (const DebugLoc &L = I->getDebugLoc())
    where = cleanFile(L->getFilename()) + ":" + std::to_string(L.getLine());
  while (!work.empty()) {
    const Value *V = work.back();
    work.pop_back();
    if (!seen.insert(V).second)
      continue;
    if (seen.size() > kReachValues) {
      cx.lastLimit = "reach_values";
      return "summary limit reached";
    }
    for (const User *U : V->users()) {
      if ((isa<CastInst>(U) && !isa<IntToPtrInst>(U)) || isa<PHINode>(U) || isa<FreezeInst>(U) ||
          (isa<SelectInst>(U) && cast<SelectInst>(U)->getCondition() != V)) {
        work.push_back(U);
        continue;
      }
      const auto *CB = dyn_cast<CallBase>(U);
      if (!CB)
        return no;
      std::string printer, why;
      int pc = printCall(cx, CB, V, printer, why);
      if (pc == 0) {
        // formatted into a buffer that is only printed (G3, design.md 5)
        std::string fn;
        int fc = formatCall(cx, CB, V, fn, why);
        if (fc == 0)
          return no;
        if (fc < 0) {
          std::string site = where + " " + fn + ": " + why;
          if (std::find(refused.begin(), refused.end(), site) == refused.end())
            refused.push_back(site);
          return no + " formatted into " + why;
        }
        foundFmt.insert(fn);
        continue;
      }
      if (pc < 0) {
        std::string site = where + " " + printer + ": " + why;
        if (std::find(refused.begin(), refused.end(), site) == refused.end())
          refused.push_back(site);
        return no + " printed with " + why;
      }
      found.insert(printer);
    }
  }
  for (const std::string &p : found) {
    std::string site = where + " " + p;
    if (std::find(sites.begin(), sites.end(), site) == sites.end())
      sites.push_back(site);
  }
  for (const std::string &p : foundFmt) {
    std::string site = where + " " + p;
    if (std::find(formatted.begin(), formatted.end(), site) == formatted.end())
      formatted.push_back(site);
  }
  return "";
}

// What an aggregate or vector type holds that may carry an address (G4, design.md 5):
// a pointer, an integer at least as wide as a pointer, a byte (8-bit integer), or a
// narrower integer or floating value. `cut`: deeper than Engine::kPointerTypeDepth.
struct TypeCarries {
  bool ptr = false, wide = false, byte = false, narrow = false, cut = false;
};
static void typeCarries(Type *T, unsigned ptrBits, TypeCarries &tc, int depth = 0) {
  if (!T || depth > Engine::kPointerTypeDepth) {
    tc.cut |= T != nullptr;
    tc.ptr = true;
    return;
  }
  if (T->isPtrOrPtrVectorTy()) {
    tc.ptr = true;
  } else if (auto *ST = dyn_cast<StructType>(T)) {
    for (Type *E : ST->elements())
      typeCarries(E, ptrBits, tc, depth + 1);
  } else if (auto *AT = dyn_cast<ArrayType>(T)) {
    typeCarries(AT->getElementType(), ptrBits, tc, depth + 1);
  } else if (auto *VT = dyn_cast<VectorType>(T)) {
    typeCarries(VT->getElementType(), ptrBits, tc, depth + 1);
  } else if (T->isIntegerTy()) {
    unsigned b = T->getIntegerBitWidth();
    (b >= ptrBits ? tc.wide : b <= 8 ? tc.byte : tc.narrow) = true;
  } else {
    tc.narrow = true; // a floating value
  }
}

// A value the function read from the bytes it received (design.md 5, member
// extent). What a pointer among them points to depends on what the received bytes
// hold, which the summary does not see, so an access through it cannot be placed
// relative to the received address. Values are followed by kind (G4):
// - 'p' a pointer (a loaded pointer, a pointer element of a loaded aggregate or
//   vector, an integer read that the function converts to a pointer): uses that
//   reach no memory (a comparison, offsets and casts whose own uses are such, a
//   conversion to an integer that is only printed) leave the summary as it is, and
//   so does passing it to a function of the module whose summary for that parameter
//   shows nothing done with it (its printed conversions are kept). Any other use
//   makes the summary incomplete (the reason is returned).
// - 'w' an integer at least as wide as a pointer (an address may be held as such an
//   integer): followed through casts and arithmetic that keep it that wide, compared,
//   branched on or only printed as an integer, it reaches no memory; made a pointer, it
//   is followed as one; handed on in any other way (stored, passed to a call, returned,
//   put into an aggregate, used as an index) it makes the summary incomplete, as a
//   pointer read does. Narrowed below a pointer's width by a conversion of C, it carries
//   no address; cut into pieces by the passes (a union or a variable read back as
//   another type: `derived`), the pieces are its bytes ('b') or a vector of them ('v':
//   an element is a piece; handed on whole, as wide as a pointer, it is incomplete). Its
//   bits kept in a floating value at least as wide as a pointer stay 'w'.
// - 'b' a byte (an 8-bit integer read, and values computed from one): the bytes of a
//   pointer read one at a time (C lets a character type read any object's bytes). A load
//   that is not a read of C (cRead: one the passes made from a memcpy or a structure
//   copy) is bytes too, whatever its width below a pointer's.
//   Handed on, it leaves the summary's sight like copied bytes: `carried` is set, and
//   the call decides by whether the member may hold pointers (as for `copies`).
// - 'n' a narrower integer or a floating value: by C's type rule it reads no bytes of a
//   pointer, except through a union. Handed on, `narrow` is set, and the call decides
//   by whether the member may hold a pointer in a union.
// Compared, branched on or only printed with an integer conversion (the read is
// recorded in `printedReads`: "file:line printer"), a value reaches no memory.
// An aggregate or vector read is followed through its elements; handed on whole, it
// is taken by what its type holds (a pointer: handed on; a wide integer: incomplete;
// a byte: carried; else narrow).
std::string loadedPointerUse(ReachCtx &cx, const Value *L, std::vector<std::string> &printed,
                             std::vector<std::string> &refused, std::vector<std::string> &printedReads,
                             std::string &carried, std::set<std::string> &follows, std::string &narrow,
                             std::vector<std::string> &formatted) {
  const unsigned ptrBits = cx.DL.getPointerSizeInBits();
  // a load that is not a read of C (cRead, engine.h: the passes made it from a memcpy or a
  // structure copy, or clang made it to pass a structure in registers) moves bytes: a value
  // narrower than a pointer read that way is bytes of what it copied ('b'), not 'n'. So is a
  // read of a bit-field's storage unit (bitFieldRead: taken as a character read, G1).
  const bool copied = isa<LoadInst>(L) && (!cRead(cast<LoadInst>(L)) || bitFieldRead(cast<LoadInst>(L)));
  auto kindOfType = [&](Type *T) -> char {
    if (T->isPointerTy())
      return 'p';
    if (T->isStructTy() || T->isArrayTy() || T->isVectorTy())
      return 'a';
    if (T->isIntegerTy())
      return T->getIntegerBitWidth() >= ptrBits ? 'w' : T->getIntegerBitWidth() <= 8 || copied ? 'b' : 'n';
    return copied ? 'b' : 'n';
  };
  std::vector<std::pair<const Value *, char>> work{{L, kindOfType(L->getType())}};
  std::string where;
  if (const auto *LI = dyn_cast<Instruction>(L))
    if (const DebugLoc &D = LI->getDebugLoc())
      where = cleanFile(D->getFilename()) + ":" + std::to_string(D.getLine());
  std::set<std::pair<const Value *, char>> seen;
  const std::string base = "a pointer read from what it received is ";
  const std::string wideBase = "an integer as wide as a pointer read from what it received is ";
  auto carry = [&]() {
    if (carried.empty())
      carried = "hands on a value read from what it received";
  };
  auto narrowed = [&]() {
    if (narrow.empty())
      narrow = "hands on a value narrower than a pointer read from what it received";
  };
  // The kind of a value U computed from one of kind k (a cast, arithmetic, a phi or select).
  // A byte stays a byte; a narrow value carries no pointer's bytes. From an integer as wide
  // as a pointer ('w') or a vector holding one's bits ('v'): a move (phi, select), a cast
  // that keeps the bits (bitcast) and any operation the passes made (not cOp: SROA reads a
  // union member or part of a variable stored as another type by casts, shifts and
  // truncations of what was stored) keep what they hold of its bits: as wide as a pointer,
  // 'w'; a vector, 'v'; narrower, bytes of it ('b'). A conversion or arithmetic of C keeps an
  // address in a result at least as wide as a pointer, an integer or a floating value ('w');
  // narrowed below a pointer's width by C, it carries no address (G4).
  auto derived = [&](char k, const Value *U) -> char {
    if (k == 'b' || k == 'n')
      return k;
    Type *T = U->getType();
    uint64_t bits = T->isSized() ? cx.DL.getTypeSizeInBits(T).getFixedValue() : 0;
    if (T->isVectorTy())
      return 'v';
    bool keepsBits = isa<BitCastInst>(U) || isa<PHINode>(U) || isa<SelectInst>(U) || isa<FreezeInst>(U) || !cOp(U);
    if (keepsBits)
      return bits >= ptrBits ? 'w' : 'b';
    if ((T->isIntegerTy() || T->isFloatingPointTy()) && bits >= ptrBits)
      return 'w';
    return 'x';
  };
  while (!work.empty()) {
    auto [V, kind] = work.back();
    work.pop_back();
    if (kind == 'x' || !seen.insert({V, kind}).second)
      continue;
    if (seen.size() > kReachValues) {
      cx.lastLimit = "reach_values";
      return "summary limit reached";
    }
    Type *T = V->getType();
    if (kind == 'v') {
      // a vector holding bits of an address (derived): an element is a piece of it (all of it when as wide
      // as a pointer); handed on whole, it hands on what it holds
      for (const User *U : V->users()) {
        if (isa<ExtractElementInst>(U)) {
          uint64_t eb = cx.DL.getTypeSizeInBits(U->getType()).getFixedValue();
          work.push_back({U, eb >= ptrBits ? 'w' : 'b'});
        } else if (isa<CastInst>(U) || isa<BinaryOperator>(U) || isa<UnaryOperator>(U) || isa<PHINode>(U) ||
                   isa<FreezeInst>(U) || isa<ShuffleVectorInst>(U) || isa<InsertElementInst>(U) ||
                   (isa<SelectInst>(U) && cast<SelectInst>(U)->getCondition() != V)) {
          work.push_back({U, derived('v', U)});
        } else if (isa<CmpInst>(U) || isa<SelectInst>(U) || isa<BranchInst>(U) || isa<SwitchInst>(U) ||
                   isa<DbgInfoIntrinsic>(U)) {
          continue;
        } else if (cx.DL.getTypeSizeInBits(T).getFixedValue() >= ptrBits) {
          return wideBase + "handed on";
        } else {
          carry();
        }
      }
      continue;
    }
    if (kind == 'a') {
      TypeCarries tc;
      typeCarries(T, ptrBits, tc);
      if (tc.cut) {
        ++cx.typeDepthHits;
        cx.lastLimit = "pointer_type_depth";
        return "summary limit reached";
      }
      for (const User *U : V->users()) {
        if (isa<ExtractValueInst>(U) || isa<ExtractElementInst>(U))
          work.push_back({U, kindOfType(U->getType())});
        else if (isa<PHINode>(U) || isa<FreezeInst>(U) || isa<ShuffleVectorInst>(U) || isa<InsertValueInst>(U) ||
                 isa<InsertElementInst>(U) || (isa<SelectInst>(U) && cast<SelectInst>(U)->getCondition() != V))
          work.push_back({U, 'a'});
        else if (isa<DbgInfoIntrinsic>(U) || isa<CmpInst>(U) || isa<SelectInst>(U))
          continue;
        else if (tc.ptr)
          return base + "handed on";
        else if (tc.wide)
          return wideBase + "handed on";
        else if (tc.byte || (tc.narrow && copied))
          carry();
        else if (tc.narrow)
          narrowed();
      }
      continue;
    }
    if (kind != 'p') {
      for (const User *U : V->users()) {
        if (isa<IntToPtrInst>(U)) {
          work.push_back({U, 'p'});
        } else if (isa<InsertValueInst>(U) || isa<InsertElementInst>(U)) {
          // put into an aggregate: what the aggregate carries is followed by its own uses
          if (kind == 'w')
            work.push_back({U, 'a'});
          else
            work.push_back({U, kind});
        } else if (isa<CastInst>(U) || isa<BinaryOperator>(U) || isa<UnaryOperator>(U) || isa<PHINode>(U) ||
                   isa<FreezeInst>(U) || (isa<SelectInst>(U) && cast<SelectInst>(U)->getCondition() != V)) {
          work.push_back({U, derived(kind, U)});
        } else if (isa<CmpInst>(U) || isa<SelectInst>(U) || isa<BranchInst>(U) || isa<SwitchInst>(U) ||
                   isa<DbgInfoIntrinsic>(U)) {
          continue; // a condition: no memory is reached
        } else {
          std::string printer, why;
          const auto *CB = dyn_cast<CallBase>(U);
          if (CB && printCall(cx, CB, V, printer, why) == 1) {
            if (std::string site = where + " " + printer;
                std::find(printedReads.begin(), printedReads.end(), site) == printedReads.end())
              printedReads.push_back(site);
          } else if (kind == 'w') {
            return wideBase + "handed on";
          } else if (kind == 'b') {
            carry();
          } else {
            narrowed();
          }
        }
      }
      continue;
    }
    for (const User *U : V->users()) {
      if (isa<GEPOperator>(U) || isa<BitCastOperator>(U) || isa<AddrSpaceCastInst>(U) || isa<PHINode>(U) ||
          isa<FreezeInst>(U) || isa<SelectInst>(U)) {
        work.push_back({U, 'p'});
      } else if (isa<ICmpInst>(U) || isa<DbgInfoIntrinsic>(U) ||
                 (isa<IntrinsicInst>(U) && cast<IntrinsicInst>(U)->isLifetimeStartOrEnd())) {
        continue;
      } else if (isa<LoadInst>(U) || isa<MemIntrinsic>(U)) {
        return base + "followed";
      } else if (const auto *SI = dyn_cast<StoreInst>(U)) {
        return base + (SI->getValueOperand() == V ? "handed on" : "followed");
      } else if (const auto *CB = dyn_cast<CallBase>(U)) {
        if (CB->getCalledOperand() == V)
          return base + "called";
        const Function *G = dyn_cast<Function>(CB->getCalledOperand()->stripPointerCasts());
        for (unsigned i = 0; i < CB->arg_size(); ++i) {
          if (CB->getArgOperand(i) != V)
            continue;
          // a function of the module that is seen to do nothing with it
          if (!G || G->isDeclaration() || i >= G->arg_size())
            return base + "handed on";
          if (replaceableDefinition(*G))
            return G->getName().str() + ": a definition that can be replaced at link time";
          Reach c = reachOf(cx, *G, i);
          if (c.any || !c.complete || !c.calls.empty() || !c.hiArgs.empty() || !c.handoff.empty() ||
              !c.copies.empty() || !c.narrow.empty() || !c.stores.empty() || !c.returnsAt.empty() ||
              !c.lengths.empty())
            return base + "handed on";
          // what it does is only to print it: those conversions are relied on here
          for (const std::string &p : c.printed)
            if (std::find(printed.begin(), printed.end(), p) == printed.end())
              printed.push_back(p);
          for (const std::string &p : c.printRefused)
            if (std::find(refused.begin(), refused.end(), p) == refused.end())
              refused.push_back(p);
          for (const std::string &p : c.formatted)
            if (std::find(formatted.begin(), formatted.end(), p) == formatted.end())
              formatted.push_back(p);
          if (!G->hasLocalLinkage())
            follows.insert(G->getName().str());
          follows.insert(c.follows.begin(), c.follows.end());
        }
      } else if (isa<PtrToIntOperator>(U)) {
        std::string w = isa<Instruction>(U) ? printOnly(cx, cast<Instruction>(U), printed, refused, formatted)
                                            : std::string("converted to an integer");
        if (w == "summary limit reached")
          return w;
        if (!w.empty())
          return base + w;
      } else {
        return base + "handed on";
      }
    }
  }
  return "";
}

// The object (a stack object of F, or a parameter of F) that P points into at a
// constant byte offset, through constant offsets and casts; nullptr otherwise.
static const Value *constBaseIn(const DataLayout &DL, const Function &F, const Value *P, int64_t &off) {
  APInt o(DL.getIndexTypeSizeInBits(P->getType()), 0);
  const Value *B = P->stripAndAccumulateConstantOffsets(DL, o, /*AllowNonInbounds=*/true);
  off = o.getSExtValue();
  if (const auto *AI = dyn_cast<AllocaInst>(B); AI && AI->getFunction() == &F)
    return AI;
  if (const auto *A = dyn_cast<Argument>(B); A && A->getParent() == &F)
    return A;
  return nullptr;
}

// Whether a stack object may hold a pointer in a union (G2, design.md 5): its debug type
// has a union anywhere (without a debug type: its IR type has a union, or a structure
// type without a name). A function given the object that hands on a value narrower than a
// pointer read from it may then hand on bytes of the pointer the object keeps (C11
// 6.5.2.3: a union member read after another was stored reinterprets its bytes).
static bool localHasUnion(const AllocaInst *AI) {
  auto decls = findDbgDeclares(const_cast<AllocaInst *>(AI));
  const DIType *t =
      decls.size() == 1 && decls.front()->getVariable() ? decls.front()->getVariable()->getType() : nullptr;
  std::function<bool(const DIType *, int)> di = [&](const DIType *x, int depth) -> bool {
    diNames(x); // below typedefs and qualifiers
    if (!x || depth > Engine::kPointerTypeDepth)
      return true;
    if (isa<DIBasicType>(x) || isa<DIDerivedType>(x))
      return false; // a scalar or a pointer
    const auto *C = dyn_cast<DICompositeType>(x);
    if (!C)
      return true;
    switch (C->getTag()) {
    case dwarf::DW_TAG_enumeration_type:
      return false;
    case dwarf::DW_TAG_array_type:
      return di(C->getBaseType(), depth + 1);
    case dwarf::DW_TAG_structure_type:
    case dwarf::DW_TAG_class_type:
      for (const DINode *e : C->getElements())
        if (const auto *D = dyn_cast<DIDerivedType>(e);
            D && D->getTag() == dwarf::DW_TAG_member && di(D->getBaseType(), depth + 1))
          return true;
      return false;
    default:
      return true; // a union, or a form not followed
    }
  };
  if (t)
    return di(t, 0);
  std::function<bool(Type *, int)> ir = [&](Type *T, int depth) -> bool {
    if (depth > Engine::kPointerTypeDepth)
      return true;
    if (auto *ST = dyn_cast<StructType>(T)) {
      if (!ST->hasName() || ST->getName().starts_with("union."))
        return true;
      for (Type *E : ST->elements())
        if (ir(E, depth + 1))
          return true;
      return false;
    }
    if (auto *AT = dyn_cast<ArrayType>(T))
      return ir(AT->getElementType(), depth + 1);
    return false;
  };
  return ir(AI->getAllocatedType(), 0);
}

Reach reachOf(ReachCtx &cx, const Function &F, unsigned idx) {
  auto key = std::make_pair(&F, idx);
  auto mi = cx.memo.find(key);
  if (mi != cx.memo.end())
    return mi->second;
  Reach r;
  if (!cx.stack.insert(key).second) {
    r.incomplete("a recursive call");
    return r;
  }
  const DataLayout &DL = cx.DL;
  // values derived from the parameter, with the distance range from the address received
  struct Item {
    const Value *V;
    int64_t lo, hi;
    bool open = false; // the distance has no upper bound known here (a pointer into a string)
  };
  std::vector<Item> work{{F.getArg(idx), 0, 0, false}};
  std::set<const Value *> opened;
  std::map<const Value *, std::pair<int64_t, int64_t>> at;
  std::map<const Value *, int> widened;
  std::vector<const Value *> distanceFrom; // the other sides of distances taken from the parameter
  size_t visits = 0;
  // G2: cells of F's own stack objects that keep the received pointer (offset, distance)
  std::map<const AllocaInst *, std::set<std::pair<int64_t, int64_t>>> locals;
  auto keepIn = [&](const Value *Dst, int64_t d, int64_t lo, int64_t hi) {
    int64_t off = 0;
    const Value *B = lo == hi ? constBaseIn(DL, F, Dst, off) : nullptr;
    if (const auto *AI = dyn_cast_or_null<AllocaInst>(B))
      locals[AI].insert({off + d, lo});
    else if (const auto *A = dyn_cast_or_null<Argument>(B))
      r.stores.push_back({A->getArgNo(), off + d, lo});
    else
      r.handOff("stored as a value");
  };
  std::map<const AllocaInst *, size_t> localsSeen; // cells already checked per object
  for (bool again = true; again && r.complete;) {
  again = false;
  while (!work.empty() && r.complete) {
    Item it = work.back();
    work.pop_back();
    auto [pos, fresh] = at.insert({it.V, {it.lo, it.hi}});
    if (!fresh) {
      auto &have = pos->second;
      if (it.lo >= have.first && it.hi <= have.second && (!it.open || opened.count(it.V)))
        continue;
      if (++widened[it.V] > kReachWiden) {
        r.incomplete("a pointer moved by a distance that grows (a loop)", "reach_widen");
        r.rangePartial = true;
        ++cx.cuts["reach_widen"];
        break;
      }
      have = {std::min(have.first, it.lo), std::max(have.second, it.hi)};
      it.lo = have.first;
      it.hi = have.second;
    }
    if (it.open)
      opened.insert(it.V);
    bool open = opened.count(it.V) > 0;
    if (++visits > kReachValues) {
      if (r.complete)
        ++cx.cuts["reach_values"];
      r.incomplete("summary limit reached", "reach_values");
      break;
    }
    const Value *V = it.V;
    int64_t lo = it.lo, hi = it.hi;
    for (const User *U : V->users()) {
      if (!r.complete)
        break;
      if (const auto *G = dyn_cast<GEPOperator>(U)) {
        if (G->getPointerOperand() != V) {
          r.incomplete("used as an index");
          continue;
        }
        int64_t a = lo, b = hi;
        if (gepRange(DL, G, a, b))
          work.push_back({G, a, b, open});
        else
          r.incomplete("moved by a distance not known");
      } else if (isa<BitCastOperator>(U) || isa<AddrSpaceCastInst>(U) || isa<PHINode>(U) || isa<FreezeInst>(U)) {
        work.push_back({U, lo, hi, open});
      } else if (const auto *SL = dyn_cast<SelectInst>(U)) {
        if (SL->getCondition() == V)
          r.incomplete("used as a condition");
        else
          work.push_back({U, lo, hi, open});
      } else if (isa<ICmpInst>(U) || isa<DbgInfoIntrinsic>(U) ||
                 (isa<IntrinsicInst>(U) && cast<IntrinsicInst>(U)->isLifetimeStartOrEnd())) {
        continue;
      } else if (ptrDistance(U, distanceFrom)) {
        continue; // a distance; its other side is checked when the walk is done
      } else if (open) {
        r.incomplete("an access through a pointer into a string of a length not known");
      } else if (const auto *LI = dyn_cast<LoadInst>(U)) {
        if (LI->getType()->isSized())
          r.access(lo, hi + (int64_t)DL.getTypeStoreSize(LI->getType()));
        // a value read from the received bytes: followed (design.md 5)
        std::string carried, narrow;
        std::string w =
            loadedPointerUse(cx, LI, r.printed, r.printRefused, r.printedReads, carried, r.follows, narrow,
                             r.formatted);
        if (!w.empty()) {
          if (w == "summary limit reached" && r.complete)
            ++cx.cuts[cx.lastLimit];
          r.incomplete(w, w == "summary limit reached" ? cx.lastLimit : std::string());
        }
        if (!carried.empty() && r.copies.empty())
          r.copies = carried;
        if (!narrow.empty() && r.narrow.empty())
          r.narrow = narrow;
      } else if (const auto *SI = dyn_cast<StoreInst>(U)) {
        if (SI->getValueOperand() == V)
          keepIn(SI->getPointerOperand(), 0, lo, hi); // F's own stack object, a parameter's, or handed on
        else
          r.access(lo, hi + (int64_t)DL.getTypeStoreSize(SI->getValueOperand()->getType()));
      } else if (const auto *MI = dyn_cast<MemIntrinsic>(U)) {
        if (const auto *MT = dyn_cast<MemTransferInst>(MI); MT && MT->getRawSource() == V && r.copies.empty())
          r.copies = "copies the bytes it received";
        const Value *L = MI->getLength();
        const auto *MT = dyn_cast<MemTransferInst>(MI);
        if (const auto *CI = dyn_cast<ConstantInt>(L))
          r.access(lo, hi + CI->getSExtValue());
        else if (const auto *A = dyn_cast<Argument>(L); A && A->getParent() == &F && lo == hi)
          r.hiArgs.push_back({A->getArgNo(), lo});
        else if (MT && MT->getRawSource() == V && MT->getRawDest() != V) {
          // a copy out of the received bytes of a length not known: recorded with its site (a model entry
          // may give the length at the call, design.md 5); it is not a complete summary without it
          std::string site = F.getName().str();
          if (const DebugLoc &D = MI->getDebugLoc())
            site = cleanFile(D->getFilename()) + ":" + std::to_string(D.getLine());
          r.lengths.push_back({site, lo, hi});
        } else {
          r.incomplete("a copy or fill of a length not known");
        }
      } else if (const auto *CB = dyn_cast<CallBase>(U)) {
        const Function *G = dyn_cast<Function>(CB->getCalledOperand()->stripPointerCasts());
        if (CB->getCalledOperand() == V) {
          r.incomplete("called");
          continue;
        }
        if (!G) {
          r.handOff("passed to a call through a pointer");
          continue;
        }
        for (unsigned i = 0; i < CB->arg_size() && r.complete; ++i) {
          if (CB->getArgOperand(i) != V)
            continue;
          if (!G->isDeclaration()) {
            // a nested callee whose definition the linker may replace is not summarised
            // (as a direct callee defined by more than one module is not, design.md 5)
            if (replaceableDefinition(*G)) {
              r.incomplete(G->getName().str() + ": a definition that can be replaced at link time");
              continue;
            }
            if (i < G->arg_size()) {
              if (!G->hasLocalLinkage())
                r.follows.insert(G->getName().str());
              Reach c = reachOf(cx, *G, i);
              addCallee(r, F, CB, c, lo, hi);
              // what the callee stored through one of its parameters: through this call's argument
              for (const auto &[k, d, dist] : c.stores) {
                if (k < CB->arg_size() && lo == hi)
                  keepIn(CB->getArgOperand(k), d, lo + dist, lo + dist);
                else
                  r.handOff("stored as a value");
              }
              // returned at a constant distance: the call's result is the received pointer there
              for (int64_t d : c.returnsAt)
                if (CB->getType()->isPointerTy())
                  work.push_back({CB, lo + d, hi + d, open});
            } else {
              r.handOff("passed as a variable argument");
            }
            continue;
          }
          const LibSize *L = nullptr;
          for (const LibSize &l : kLibSizes)
            if (G->getName() == l.name)
              L = &l;
          if (L) {
            if ((int)i != L->ptrA && (int)i != L->ptrB)
              continue;
            // the source of a copy (memcpy, memmove, strncpy)
            if ((int)i == L->ptrB && (G->getName() == "memcpy" || G->getName() == "memmove" ||
                                      G->getName() == "strncpy") &&
                r.copies.empty())
              r.copies = "copies the bytes it received";
            Reach c;
            if ((unsigned)L->size < CB->arg_size())
              c.hiArgs.push_back({(unsigned)L->size, 0});
            addCallee(r, F, CB, c, lo, hi);
            // the pointer it returns is its first argument (memcpy, memmove, memset,
            // strncpy); any other returned pointer is not placed
            if (CB->getType()->isPointerTy() && !CB->use_empty()) {
              if ((int)i == L->ptrA)
                work.push_back({CB, lo, hi, open});
              else
                r.incomplete("a pointer returned by a call that received it");
            }
            continue;
          }
          // a function of another module (or of no module of the build): judged
          // with the build's summaries when the address is checked
          Reach::Call k{G->getName().str(), i, lo, hi, {}};
          for (unsigned a = 0; a < CB->arg_size(); ++a) {
            const Value *A = CB->getArgOperand(a);
            if (const auto *CI = dyn_cast<ConstantInt>(A))
              k.argmap.push_back({a, 'c', CI->getSExtValue()});
            else if (const auto *P = dyn_cast<Argument>(A); P && P->getParent() == &F)
              k.argmap.push_back({a, 'p', (int64_t)P->getArgNo()});
          }
          r.calls.push_back(std::move(k));
          // a pointer it returns may lie in what it received
          if (!CB->getType()->isPointerTy() || CB->use_empty())
            continue;
          const LibInto *In = nullptr;
          for (const LibInto &l : kLibInto)
            if (G->getName() == l.name)
              In = &l;
          if (In && i == 0) {
            const auto *N = In->len >= 0 && (unsigned)In->len < CB->arg_size()
                                ? dyn_cast<ConstantInt>(CB->getArgOperand(In->len))
                                : nullptr;
            if (N && N->getSExtValue() > 0)
              work.push_back({CB, lo, hi + N->getSExtValue() - 1, false});
            else
              work.push_back({CB, lo, hi, true});
          } else {
            r.incomplete("a pointer returned by a call that received it");
          }
        }
      } else if (isa<ReturnInst>(U)) {
        if (lo == hi)
          r.returnsAt.insert(lo); // the caller follows the call's result
        else
          r.handOff("returned");
      } else if (isa<PtrToIntOperator>(U)) {
        // only printed: no memory is touched (design.md 5); anything else is not placed
        std::string w = isa<Instruction>(U)
                            ? printOnly(cx, cast<Instruction>(U), r.printed, r.printRefused, r.formatted)
                            : std::string("converted to an integer");
        if (!w.empty()) {
          if (w == "summary limit reached" && r.complete)
            ++cx.cuts[cx.lastLimit];
          r.incomplete(w, w == "summary limit reached" ? cx.lastLimit : std::string());
        }
      } else {
        r.incomplete(std::string("used by ") +
                     (isa<Instruction>(U) ? cast<Instruction>(U)->getOpcodeName() : "a constant"));
      }
    }
  }
  // G2 (design.md 5): a stack object of F that keeps the received pointer. Followed
  // only when the object stays in F: its address is used by loads and stores of F,
  // compared, or passed to functions of the module whose summary for it is complete,
  // keeps nothing, copies nothing out, gives it to no other module and hands it on
  // only by returning it at a constant distance (the call's result is followed as
  // the object). A read of a cell that keeps the received pointer gives that pointer
  // back: it is followed as the received pointer (a read of part of it, or at a place
  // not known, is not followed). A function given the object reads the pointer back
  // only to compare or print it (its summary is complete). When the object is not
  // shown to stay in F, the received pointer is handed on, as any pointer stored as
  // a value is (`handoff` says why: "stored as a value in a stack object that ...").
  for (auto &[AI, cells] : locals) {
    if (!r.complete || localsSeen[AI] == cells.size())
      continue;
    localsSeen[AI] = cells.size();
    int64_t psize = DL.getPointerSize();
    std::vector<std::pair<const Value *, std::optional<int64_t>>> lw{{AI, 0}};
    std::set<std::pair<const Value *, std::optional<int64_t>>> lseen;
    std::string failed;
    auto fail = [&](const std::string &w) {
      if (failed.empty())
        failed = w;
    };
    std::vector<Item> readBack;
    while (!lw.empty() && r.complete && failed.empty()) {
      auto [P, off] = lw.back();
      lw.pop_back();
      if (!lseen.insert({P, off}).second)
        continue;
      if (lseen.size() > kReachValues) {
        if (r.complete)
          ++cx.cuts["reach_values"];
        r.incomplete("summary limit reached", "reach_values");
        break;
      }
      auto overlaps = [&](int64_t a, int64_t b) {
        for (const auto &c : cells)
          if (a < c.first + psize && c.first < b)
            return true;
        return false;
      };
      for (const User *U : P->users()) {
        if (!r.complete || !failed.empty())
          break;
        if (const auto *G = dyn_cast<GEPOperator>(U)) {
          APInt o(DL.getIndexTypeSizeInBits(G->getType()), 0);
          if (off && G->getPointerOperand() == P && G->accumulateConstantOffset(DL, o))
            lw.push_back({U, *off + o.getSExtValue()});
          else
            lw.push_back({U, std::nullopt});
        } else if (isa<BitCastOperator>(U) || isa<AddrSpaceCastInst>(U)) {
          lw.push_back({U, off});
        } else if (isa<PHINode>(U) || isa<SelectInst>(U) || isa<FreezeInst>(U)) {
          if (const auto *SL = dyn_cast<SelectInst>(U); SL && SL->getCondition() == P)
            fail("is used as a condition");
          else
            lw.push_back({U, std::nullopt});
        } else if (const auto *LI = dyn_cast<LoadInst>(U)) {
          int64_t sz = DL.getTypeStoreSize(LI->getType());
          if (!off) {
            fail("is read at a place not known");
          } else if (overlaps(*off, *off + sz)) {
            bool exact = false;
            for (const auto &c : cells)
              if (c.first == *off && LI->getType()->isPointerTy()) {
                readBack.push_back({LI, c.second, c.second, false}); // the received pointer, read back
                exact = true;
              }
            if (!exact)
              fail("is read back in part");
          }
        } else if (const auto *SI = dyn_cast<StoreInst>(U)) {
          if (SI->getValueOperand() == P)
            fail("has its address stored");
        } else if (const auto *MI = dyn_cast<MemIntrinsic>(U)) {
          const auto *MT = dyn_cast<MemTransferInst>(MI);
          if (MT && MT->getRawSource() == P) {
            const auto *N = dyn_cast<ConstantInt>(MI->getLength());
            if (!off || !N || overlaps(*off, *off + N->getSExtValue()))
              fail("is copied out");
          }
        } else if (isa<ICmpInst>(U) || isa<DbgInfoIntrinsic>(U) ||
                   (isa<IntrinsicInst>(U) && cast<IntrinsicInst>(U)->isLifetimeStartOrEnd())) {
          continue;
        } else if (const auto *CB = dyn_cast<CallBase>(U)) {
          const Function *G = dyn_cast<Function>(CB->getCalledOperand()->stripPointerCasts());
          if (CB->getCalledOperand() == P) {
            fail("is called");
            continue;
          }
          for (unsigned i = 0; i < CB->arg_size() && r.complete && failed.empty(); ++i) {
            if (CB->getArgOperand(i) != P)
              continue;
            if (!G || G->isDeclaration() || replaceableDefinition(*G) || i >= G->arg_size()) {
              fail("is passed to " + (G ? G->getName().str() : std::string("a call through a pointer")));
              continue;
            }
            Reach c = reachOf(cx, *G, i);
            // a value narrower than a pointer read from the object and handed on: bytes of the pointer
            // it keeps when the object holds it in a union (C's type rule does not keep them apart there)
            bool narrowInUnion = !c.narrow.empty() && localHasUnion(AI);
            if (!c.complete || !c.handoff.empty() || !c.stores.empty() || !c.copies.empty() ||
                !c.calls.empty() || !c.lengths.empty() || narrowInUnion) {
              fail("is passed to " + G->getName().str() + ", which " +
                   (!c.complete ? c.why : !c.handoff.empty() ? c.handoff
                                      : !c.stores.empty()   ? std::string("stores it")
                                      : !c.copies.empty()   ? c.copies
                                      : !c.calls.empty()    ? std::string("gives it to another module")
                                      : !c.lengths.empty()  ? std::string("copies a length not known from it")
                                                            : c.narrow + ", and the object may hold it in a union"));
              continue;
            }
            for (const std::string &p : c.printed) // the pointer read back may be printed there
              if (std::find(r.printed.begin(), r.printed.end(), p) == r.printed.end())
                r.printed.push_back(p);
            for (const std::string &p : c.formatted)
              if (std::find(r.formatted.begin(), r.formatted.end(), p) == r.formatted.end())
                r.formatted.push_back(p);
            if (!G->hasLocalLinkage())
              r.follows.insert(G->getName().str());
            r.follows.insert(c.follows.begin(), c.follows.end());
            for (int64_t d : c.returnsAt)
              lw.push_back({CB, off ? std::optional<int64_t>(*off + d) : std::nullopt});
          }
        } else {
          fail("is used by " + std::string(isa<Instruction>(U) ? cast<Instruction>(U)->getOpcodeName()
                                                              : "a constant"));
        }
      }
    }
    if (!failed.empty()) {
      r.handOff("stored as a value in a stack object that " + failed);
      continue;
    }
    // the object stays in F: the reads of the cells give the received pointer back
    for (const Item &it : readBack)
      work.push_back(it);
    again |= !readBack.empty();
    r.keptInLocals += cells.size();
  }
  }
  // a distance from a pointer that is not derived from the parameter alone (also
  // a phi or select that may be another pointer): the address received can be
  // rebuilt from that pointer, out of the walk's sight
  for (const Value *O : distanceFrom) {
    std::set<const Value *> met;
    if (r.complete && (!at.count(O) || !onlyFromParam(O, F.getArg(idx), met)))
      r.incomplete("its distance from another pointer is taken");
  }
  cx.stack.erase(key);
  if (r.calls.size() > kReachCalls) {
    r.calls.resize(kReachCalls);
    ++cx.cuts["reach_calls"];
    r.incomplete("summary limit reached", "reach_calls");
  }
  cx.memo[key] = r;
  return r;
}
} // namespace

void writeModuleSymbols(const Module &M, const std::string &modName, const PrintModel &pm, std::string &o) {
  const std::map<std::string, unsigned> &printers = pm.printers;
  std::set<std::string> defines, references;
  auto add = [&](const GlobalValue &G) {
    if (!G.hasName() || G.getName().starts_with("llvm."))
      return;
    if (G.isDeclaration())
      references.insert(G.getName().str());
    else if (!G.hasLocalLinkage())
      defines.insert(G.getName().str());
  };
  for (const Function &F : M)
    add(F);
  for (const GlobalVariable &GV : M.globals())
    add(GV);
  for (const GlobalAlias &GA : M.aliases())
    add(GA);
  o = "{\"module\":";
  jsonStr(o, modName);
  o += ",";
  putNames(o, "defines", defines);
  o += ",";
  putNames(o, "references", references);
  // the types and reach of the pointer parameters of the external functions
  ReachCtx cx{M.getDataLayout(), {}, {}, &printers, &pm};
  std::string params, reach;
  std::set<std::string> varargs;
  for (const Function &F : M) {
    if (F.isDeclaration() || F.hasLocalLinkage())
      continue;
    const DISubprogram *SP = F.getSubprogram();
    auto types = SP && SP->getType() ? SP->getType()->getTypeArray() : DITypeRefArray(nullptr);
    std::string pt, rc;
    bool anyPtr = false;
    for (unsigned i = 0; i < F.arg_size(); ++i) {
      if (!F.getArg(i)->getType()->isPointerTy()) {
        pt += std::string(i ? "," : "") + "null";
        continue;
      }
      anyPtr = true;
      // the C type the parameter points to
      const DIType *t = types.get() && i + 1 < types.size() ? types[i + 1] : nullptr;
      std::set<std::string> ptrNames = diNames(t);
      const auto *PT = dyn_cast_or_null<DIDerivedType>(t);
      const DIType *pointee = PT && PT->getTag() == dwarf::DW_TAG_pointer_type ? PT->getBaseType() : nullptr;
      std::set<std::string> names = pointee ? diNames(pointee) : std::set<std::string>();
      if (names.empty() || !pointee) {
        pt += std::string(i ? "," : "") + "null";
      } else {
        pt += std::string(i ? "," : "") + "{";
        putNames(pt, "names", names);
        pt += ",\"size\":" + std::to_string(pointee->getSizeInBits() / 8) + "}";
      }
      Reach r = reachOf(cx, F, i);
      // for a consumer in another module: a pointer kept through a parameter or returned is handed on, and
      // a copy of a length not known leaves the summary incomplete (the model may give the length at the call)
      if (!r.stores.empty())
        r.handOff("stored as a value");
      if (!r.returnsAt.empty())
        r.handOff("returned");
      if (r.complete && !r.lengths.empty()) {
        r.complete = false;
        r.why = "a copy or fill of a length not known";
        r.completeButLengths = true;
      }
      if (!rc.empty())
        rc += ",";
      rc += "\"" + std::to_string(i) + "\":{\"any\":" + std::string(r.any ? "true" : "false");
      rc += std::string(",\"complete\":") + (r.complete ? "true" : "false");
      if (!r.complete) {
        rc += ",\"why\":";
        jsonStr(rc, r.why);
      }
      if (!r.limit.empty()) {
        // cut at a limit (its own or a callee's)
        rc += ",\"limit\":";
        jsonStr(rc, r.limit);
      }
      if (r.rangePartial) // lo and hi depend on reach_widen (its own cut or a callee's)
        rc += ",\"lo_hi_partial\":true";
      if (!r.handoff.empty()) {
        rc += ",\"handoff\":";
        jsonStr(rc, r.handoff);
      }
      if (!r.copies.empty()) {
        rc += ",\"copies\":";
        jsonStr(rc, r.copies);
      }
      if (!r.narrow.empty()) {
        rc += ",\"narrow\":";
        jsonStr(rc, r.narrow);
      }
      if (!r.printed.empty()) {
        rc += ",\"printed\":[";
        for (size_t k = 0; k < r.printed.size(); ++k) {
          if (k)
            rc += ",";
          jsonStr(rc, r.printed[k]);
        }
        rc += "]";
      }
      if (!r.formatted.empty()) {
        rc += ",\"formatted\":[";
        for (size_t k = 0; k < r.formatted.size(); ++k) {
          if (k)
            rc += ",";
          jsonStr(rc, r.formatted[k]);
        }
        rc += "]";
      }
      if (!r.printRefused.empty()) {
        rc += ",\"print_refused\":[";
        for (size_t k = 0; k < r.printRefused.size(); ++k) {
          if (k)
            rc += ",";
          jsonStr(rc, r.printRefused[k]);
        }
        rc += "]";
      }
      if (!r.printedReads.empty()) {
        rc += ",\"printed_reads\":[";
        for (size_t k = 0; k < r.printedReads.size(); ++k) {
          if (k)
            rc += ",";
          jsonStr(rc, r.printedReads[k]);
        }
        rc += "]";
      }
      if (!r.follows.empty()) {
        rc += ",\"follows\":[";
        bool f1 = true;
        for (const std::string &n : r.follows) {
          if (!f1)
            rc += ",";
          f1 = false;
          jsonStr(rc, n);
        }
        rc += "]";
      }
      if (!r.stores.empty()) {
        rc += ",\"stored_into\":[";
        for (size_t k = 0; k < r.stores.size(); ++k)
          rc += std::string(k ? "," : "") + "[" + std::to_string(std::get<0>(r.stores[k])) + "," +
                std::to_string(std::get<1>(r.stores[k])) + "]";
        rc += "]";
      }
      if (!r.returnsAt.empty()) {
        rc += ",\"returns_at\":[";
        bool f1 = true;
        for (int64_t d : r.returnsAt) {
          rc += std::string(f1 ? "" : ",") + std::to_string(d);
          f1 = false;
        }
        rc += "]";
      }
      if (!r.lengths.empty()) {
        rc += ",\"lengths_not_known\":[";
        for (size_t k = 0; k < r.lengths.size(); ++k) {
          rc += std::string(k ? "," : "") + "[";
          jsonStr(rc, std::get<0>(r.lengths[k]));
          rc += "," + std::to_string(std::get<1>(r.lengths[k])) + "," + std::to_string(std::get<2>(r.lengths[k])) + "]";
        }
        rc += "]";
        rc += std::string(",\"complete_but_lengths\":") + (r.completeButLengths ? "true" : "false");
      }
      if (r.keptInLocals)
        rc += ",\"kept_in_locals\":" + std::to_string(r.keptInLocals);
      rc += ",\"lo\":" + std::to_string(r.lo) + ",\"hi\":" + std::to_string(r.hi) + ",\"hi_args\":[";
      for (size_t k = 0; k < r.hiArgs.size(); ++k)
        rc += std::string(k ? "," : "") + "[" + std::to_string(r.hiArgs[k].first) + "," +
              std::to_string(r.hiArgs[k].second) + "]";
      rc += "],\"calls\":[";
      for (size_t k = 0; k < r.calls.size(); ++k) {
        const Reach::Call &c = r.calls[k];
        rc += std::string(k ? "," : "") + "[";
        jsonStr(rc, c.fn);
        rc += "," + std::to_string(c.j) + "," + std::to_string(c.off) + "," + std::to_string(c.offHi) + ",[";
        for (size_t m = 0; m < c.argmap.size(); ++m)
          rc += std::string(m ? "," : "") + "[" + std::to_string(std::get<0>(c.argmap[m])) + ",\"" +
                std::string(1, std::get<1>(c.argmap[m])) + "\"," + std::to_string(std::get<2>(c.argmap[m])) + "]";
        rc += "]]";
      }
      rc += "]}";
    }
    // every external function is listed (its parameter count tells which
    // arguments are variable ones); the reach only for pointer parameters
    if (!params.empty())
      params += ",";
    jsonStr(params, F.getName());
    params += ":[" + pt + "]";
    if (F.isVarArg())
      varargs.insert(F.getName().str());
    if (!anyPtr)
      continue;
    if (!reach.empty())
      reach += ",";
    jsonStr(reach, F.getName());
    reach += ":{" + rc + "}";
  }
  o += ",\"params\":{" + params + "},\"reach\":{" + reach + "},";
  putNames(o, "varargs", varargs);
  // names written as strings in the module's constant data: a symbol named there
  // may be looked up by name at run time (design.md 3.12). Every string counts, the
  // compiler's own name strings of a function (__func__) too. A string of any length
  // counts (C sets no maximum length of an identifier). The constants of one
  // initializer are visited up to a limit; an initializer cut there may hold any name,
  // so the build's every definition is taken as named (loadBuildSymbols) and the cut
  // is counted (`strings_cut`, limit `string_constants_per_initializer`).
  std::set<std::string> strings;
  uint64_t stringsCut = 0;
  for (const GlobalVariable &GV : M.globals()) {
    if (!GV.hasInitializer())
      continue;
    std::vector<const Constant *> work{GV.getInitializer()};
    size_t n = 0;
    for (; !work.empty() && n < kStringConstants; ++n) {
      const Constant *C = work.back();
      work.pop_back();
      if (const auto *CDS = dyn_cast<ConstantDataSequential>(C)) {
        if (!CDS->isString())
          continue;
        StringRef str = CDS->getRawDataValues();
        // every NUL-terminated piece that has the form of a C identifier
        SmallVector<StringRef, 4> pieces;
        str.split(pieces, '\0', -1, false);
        for (StringRef piece : pieces) {
          if (piece.empty() || !(isAlpha(piece[0]) || piece[0] == '_'))
            continue;
          if (llvm::all_of(piece, [](char ch) { return isAlnum(ch) || ch == '_'; }))
            strings.insert(piece.str());
        }
        continue;
      }
      for (const Use &U : C->operands())
        if (const auto *K = dyn_cast<Constant>(U.get()); K && !isa<GlobalValue>(K))
          work.push_back(K);
    }
    if (!work.empty())
      ++stringsCut;
  }
  o += ",";
  putNames(o, "strings", strings);
  o += ",\"strings_cut\":" + std::to_string(stringsCut);
  // the limits of the summaries (design.md 8): a summary that meets one is incomplete
  // ("summary limit reached"); types deeper than the type depth count as holding a pointer;
  // the string scan cut at its limit names every definition of the build
  o += ",\"limits\":{\"values\":{\"reach_values\":" + std::to_string(kReachValues) +
       ",\"reach_widen\":" + std::to_string(kReachWiden) + ",\"reach_calls\":" + std::to_string(kReachCalls) +
       ",\"pointer_type_depth\":" + std::to_string(Engine::kPointerTypeDepth) +
       ",\"string_constants_per_initializer\":" + std::to_string(kStringConstants) +
       ",\"typedef_depth\":" + std::to_string(Engine::kTypedefDepth) +
       "},\"hits\":{\"pointer_type_depth\":" + std::to_string(cx.typeDepthHits) +
       ",\"reach_values\":" + std::to_string(cx.cuts["reach_values"]) +
       ",\"reach_widen\":" + std::to_string(cx.cuts["reach_widen"]) +
       ",\"reach_calls\":" + std::to_string(cx.cuts["reach_calls"]) +
       ",\"string_constants_per_initializer\":" + std::to_string(stringsCut) +
       ",\"typedef_depth\":" + std::to_string(limitHit("typedef_depth")) + "}}";
  o += "}\n";
}

bool Engine::loadBuildSymbols(const std::string &path, std::string &err) {
  closedWorld = ClosedWorld();
  auto buf = MemoryBuffer::getFile(path);
  if (!buf) {
    err = "cannot read " + path;
    return false;
  }
  auto parsed = json::parse((*buf)->getBuffer());
  if (!parsed) {
    err = path + ": " + toString(parsed.takeError());
    return false;
  }
  const json::Object *root = parsed->getAsObject();
  const json::Object *mods = root ? root->getObject("modules") : nullptr;
  if (!mods) {
    err = path + ": no modules";
    return false;
  }
  if (!mods->get(modName)) {
    // the module set of the build does not include this module: not known
    closedWorld.why = "module not in the build's symbol list";
    return true;
  }
  std::map<std::string, unsigned> definers; // modules defining a name (this one included)
  std::set<std::string> named;              // names written as strings anywhere in the build
  auto addNamed = [&](const json::Array *a) {
    if (a)
      for (const json::Value &v : *a)
        if (auto s = v.getAsString())
          named.insert(s->str());
  };
  // names that files of the build outside the bitcode use (the start-up script's entry symbols)
  addNamed(root->getArray("names_outside_bitcode"));
  for (const auto &kv : *mods) {
    const json::Object *m = kv.second.getAsObject();
    if (!m) {
      err = path + ": module entry is not an object";
      return false;
    }
    bool self = kv.first == modName;
    addNamed(m->getArray("strings"));
    if (m->getInteger("strings_cut").value_or(0) > 0)
      closedWorld.stringsCutIn.insert(kv.first.str()); // its strings may name any definition
    for (const char *key : {"defines", "references"})
      if (const json::Array *a = m->getArray(key))
        for (const json::Value &v : *a)
          if (auto s = v.getAsString()) {
            if (std::string(key) == "defines")
              ++definers[s->str()];
            // only names this module has: its definitions (closed world) and its declarations (callees)
            if (!self && M.getNamedValue(*s))
              closedWorld.elsewhere.insert(s->str());
          }
    // the types and reach of the pointer parameters of every external function of
    // the build (member extent; a callee may pass the address on to a third module)
    const json::Object *params = m->getObject("params");
    const json::Object *reach = m->getObject("reach");
    std::set<std::string> va;
    if (const json::Array *a = m->getArray("varargs"))
      for (const json::Value &v : *a)
        if (auto s = v.getAsString())
          va.insert(s->str());
    if (params)
      for (const auto &fp : *params) {
        BuildFn &bf = buildFns[fp.first.str()];
        if (!bf.module.empty()) {
          bf.ambiguous = true; // a second definition
          continue;
        }
        bf.module = kv.first.str();
        bf.vararg = va.count(fp.first.str()) > 0;
        if (const json::Array *a = fp.second.getAsArray())
          for (const json::Value &v : *a) {
            const json::Object *o = v.getAsObject();
            if (!o) {
              bf.params.push_back(std::nullopt);
              continue;
            }
            ParamType t;
            if (const json::Array *n = o->getArray("names"))
              for (const json::Value &x : *n)
                if (auto str = x.getAsString())
                  t.names.insert(str->str());
            t.size = o->getInteger("size").value_or(0);
            bf.params.push_back(std::move(t));
          }
        const json::Object *r = reach ? reach->getObject(fp.first) : nullptr;
        if (r)
          for (const auto &rp : *r) {
            const json::Object *o = rp.second.getAsObject();
            unsigned j = 0;
            if (!o || StringRef(rp.first).getAsInteger(10, j))
              continue;
            ReachSum rs;
            rs.any = o->getBoolean("any").value_or(false);
            rs.lo = o->getInteger("lo").value_or(0);
            rs.hi = o->getInteger("hi").value_or(0);
            // a summary written without the field (an older list) is not taken as complete
            rs.complete = o->getBoolean("complete").value_or(false);
            rs.why = o->getString("why").value_or(rs.complete ? "" : "summary without completeness").str();
            rs.handoff = o->getString("handoff").value_or("").str();
            rs.copies = o->getString("copies").value_or("").str();
            rs.narrow = o->getString("narrow").value_or("").str();
            if (const json::Array *pa = o->getArray("printed"))
              for (const json::Value &x : *pa)
                if (auto str = x.getAsString())
                  rs.printed.push_back(str->str());
            if (const json::Array *pa = o->getArray("formatted"))
              for (const json::Value &x : *pa)
                if (auto str = x.getAsString())
                  rs.formatted.push_back(str->str());
            if (const json::Array *pa = o->getArray("printed_reads"))
              for (const json::Value &x : *pa)
                if (auto str = x.getAsString())
                  rs.printedReads.push_back(str->str());
            if (const json::Array *pa = o->getArray("follows"))
              for (const json::Value &x : *pa)
                if (auto str = x.getAsString())
                  rs.follows.push_back(str->str());
            if (const json::Array *pa = o->getArray("lengths_not_known"))
              for (const json::Value &x : *pa)
                if (const json::Array *t = x.getAsArray(); t && t->size() == 3)
                  rs.lengths.push_back({(*t)[0].getAsString().value_or("").str(), (*t)[1].getAsInteger().value_or(0),
                                        (*t)[2].getAsInteger().value_or(0)});
            rs.completeButLengths = o->getBoolean("complete_but_lengths").value_or(false);
            if (const json::Array *h = o->getArray("hi_args"))
              for (const json::Value &x : *h)
                if (const json::Array *pr = x.getAsArray(); pr && pr->size() == 2)
                  rs.hiArgs.push_back({(unsigned)(*pr)[0].getAsInteger().value_or(0),
                                       (*pr)[1].getAsInteger().value_or(0)});
            if (const json::Array *c = o->getArray("calls"))
              for (const json::Value &x : *c) {
                const json::Array *e = x.getAsArray();
                if (!e || e->size() != 5) {
                  rs.complete = false;
                  rs.why = "summary of a call not read";
                  continue;
                }
                ReachSum::Call k;
                k.fn = (*e)[0].getAsString().value_or("").str();
                k.j = (unsigned)(*e)[1].getAsInteger().value_or(0);
                k.off = (*e)[2].getAsInteger().value_or(0);
                k.offHi = (*e)[3].getAsInteger().value_or(0);
                if (const json::Array *am = (*e)[4].getAsArray())
                  for (const json::Value &y : *am)
                    if (const json::Array *t = y.getAsArray(); t && t->size() == 3)
                      k.argmap.push_back({(unsigned)(*t)[0].getAsInteger().value_or(0),
                                          (*t)[1].getAsString().value_or("c").front(),
                                          (*t)[2].getAsInteger().value_or(0)});
                rs.calls.push_back(std::move(k));
              }
            bf.reach[j] = std::move(rs);
          }
      }
  }
  // a name several modules define is not one function
  for (auto &kv : buildFns)
    if (definers[kv.first] != 1)
      kv.second.ambiguous = true;
  closedWorld.known = true;
  closedWorld.modules = mods->size();
  // a definition named by a string of the build (or by a file outside the bitcode)
  // may be found by name at run time: it is not internal
  auto count = [&](const GlobalValue &G) {
    if (G.isDeclaration() || G.hasLocalLinkage())
      return;
    ++closedWorld.externalDefs;
    std::string n = G.getName().str();
    if (!closedWorld.elsewhere.count(n) && (named.count(n) || !closedWorld.stringsCutIn.empty())) {
      closedWorld.elsewhere.insert(n);
      closedWorld.namedOnly.insert(n);
    }
    if (!closedWorld.elsewhere.count(n))
      ++closedWorld.internal;
  };
  for (const Function &F : M)
    count(F);
  for (const GlobalVariable &GV : M.globals())
    count(GV);
  return true;
}

// Internal to the module: local linkage, or, when the build's module set is
// known, an external definition that no other module defines or references.
// The names for which the second part decided are recorded.
bool Engine::closedInternal(const GlobalValue *G) {
  if (!G || G->isDeclaration())
    return false;
  if (G->hasLocalLinkage())
    return true;
  if (!closedWorld.known || closedWorld.elsewhere.count(G->getName().str()))
    return false;
  closedWorld.used.insert(G->getName().str());
  return true;
}

} // namespace resdep
