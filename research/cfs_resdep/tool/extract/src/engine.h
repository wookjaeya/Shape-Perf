// Analysis engine of resdep-extract (passes 1-3 on one module).
#pragma once

#include "model.h"

#include "llvm/ADT/StringRef.h"
#include "llvm/IR/DataLayout.h"
#include "llvm/IR/Dominators.h"
#include "llvm/IR/Instructions.h"
#include "llvm/IR/Module.h"
#include "llvm/IR/Operator.h"

#include <functional>
#include <optional>
#include <tuple>
#include <map>
#include <set>
#include <string>
#include <utility>
#include <vector>

namespace resdep {

// How often a limit cut a judgment, by the limit's name in params.limits (design.md 8). The extractor runs
// on one module per process, so the counts are the module's; checks outside the engine's state use it too.
uint64_t &limitHit(const std::string &name);

// A definition the linker may replace by another one (weak, link-once, available
// externally, common, or interposable): the code the module holds for it is not
// shown to be the code that runs, so it is not followed as the module's own code.
inline bool replaceableDefinition(const llvm::Function &F) {
  return F.hasWeakLinkage() || F.hasLinkOnceLinkage() || F.hasAvailableExternallyLinkage() ||
         F.hasExternalWeakLinkage() || F.hasCommonLinkage() || F.isInterposable();
}

// The reads of C (design.md 5, C's type rule). Before its own passes run, the extractor
// tags every load clang emitted (the bitcode is built at -O0: a load is a read of an
// lvalue of the load's type), except a load whose value is passed to a call without
// `noundef` (clang passes a structure in registers that way: an aggregate read, not a
// scalar one). Loads the passes make carry no tag: SROA and mem2reg turn a memcpy or a
// structure copy into loads of the copied bytes, and those are byte copies (they carry
// the bytes of a pointer whatever their width).
inline constexpr const char *kCReadTag = "resdep.c_read";
inline bool cRead(const llvm::LoadInst *LI) { return LI && LI->getMetadata(kCReadTag) != nullptr; }
// The reads of a bit-field's storage unit (design.md 5, C's type rule), tagged the same way,
// found from the debug type of what the load reads through (bitFieldStorageRead, symbols.cpp).
// clang reads a bit-field by loading its whole storage unit, whose width says nothing of the
// field's own type (a field of a character type is read through a 64-bit unit): such a load is
// taken as a character read.
inline constexpr const char *kBitFieldTag = "resdep.bit_field";
inline bool bitFieldRead(const llvm::LoadInst *LI) { return LI && LI->getMetadata(kBitFieldTag) != nullptr; }
bool bitFieldStorageRead(const llvm::LoadInst *LI);
// The conversions and arithmetic of C (G4, design.md 5), tagged the same way: every cast,
// binary and unary operation clang emitted. Those the passes make carry no tag: SROA turns
// a read of a union member or of part of a variable after a store of another type into a
// cast, a shift and a truncation of the stored value (the bytes of what was stored, not a
// conversion of C).
inline constexpr const char *kCOpTag = "resdep.c_op";
inline bool cOp(const llvm::Value *V) {
  const auto *I = llvm::dyn_cast<llvm::Instruction>(V);
  return I && I->getMetadata(kCOpTag) != nullptr;
}

// A pointer converted to an integer only to subtract another converted pointer:
// the result is a distance. The pointer on the other side of each subtraction is
// added to `others`. A distance carries no address only when the other pointer
// is derived from the same object or parameter (then the distance does not
// depend on where that object lies); the callers check that once their walk is
// done, and otherwise treat the pointer as converted to an integer.
inline bool ptrDistance(const llvm::User *U, std::vector<const llvm::Value *> &others) {
  const auto *PI = llvm::dyn_cast<llvm::PtrToIntOperator>(U);
  if (!PI || U->use_empty())
    return false;
  std::vector<const llvm::Value *> found;
  for (const llvm::User *D : U->users()) {
    const auto *O = llvm::dyn_cast<llvm::Operator>(D);
    if (!O || O->getOpcode() != llvm::Instruction::Sub)
      return false;
    const auto *A = llvm::dyn_cast<llvm::PtrToIntOperator>(O->getOperand(0));
    const auto *B = llvm::dyn_cast<llvm::PtrToIntOperator>(O->getOperand(1));
    if (!A || !B)
      return false;
    found.push_back((A == U ? B : A)->getPointerOperand());
  }
  others.insert(others.end(), found.begin(), found.end());
  return true;
}

// A pointer value: either an address or some other value (null, function, undef).
struct PV {
  bool isAddr = false;
  Addr a;
  AVp other;
};
using PVs = std::vector<PV>;

using MemoKey = std::pair<const llvm::Value *, int>;

// Evaluation context of one function body.
//   keep == true : parameters stay symbolic (used to summarise return values)
//   keep == false: parameters are bound to the arguments of `call`
// No frame (nullptr) means: parameters are replaced by the arguments of all
// call sites found in the module.
struct Frame {
  const llvm::Function *F = nullptr;
  bool keep = false;
  const llvm::CallBase *call = nullptr;
  Frame *parent = nullptr;
  int rem = 0;
  std::map<unsigned, AVp> av;
  std::map<unsigned, PVs> pv;
  std::map<MemoKey, AVp> memoAV;
  std::map<MemoKey, PVs> memoPV;
};

struct ApiArg {
  unsigned index = 0;
  std::string role;
  std::string via; // optional, from the model: "location" means the pointer itself is the key
  int extentArg = -1; // optional, from the model: the bytes touched through this argument are [0, argument extentArg)
};
// Arguments of a NUL-terminated bounded string copy with an optional fallback.
struct BufferTransform {
  unsigned dst, src, fallback, dstSize, srcSize;
};
using BufferTransforms = std::map<std::string, BufferTransform>;

struct ApiSpec {
  std::vector<ApiArg> args;
};
// The size field of a message header and the functions that set it or copy as many bytes of a message as it
// gives (model message_size, design.md 5)
struct MessageSizeModel {
  bool known = false;
  int64_t fieldOffset = 0, fieldBytes = 0, sizeOffset = 0, fieldMax = 0;
  std::map<std::string, std::pair<unsigned, unsigned>> setBy; // function -> (message argument, size argument)
  struct Copier {
    unsigned messageArg = 0;
    bool readsOnly = false;
    std::set<std::string> sites; // "path:line" of the copies whose length is the message size
  };
  std::map<std::string, Copier> copiesBySize;
};

// A write to memory found in the module.
struct WEvent {
  enum Kind : uint8_t { Store, ApiOut, Fmt, BoundedString, Copy, Memset, Escape } kind = Store;
  Addr dst;
  int64_t size = -1; // bytes written when known
  const llvm::Instruction *inst = nullptr;
  const llvm::Value *val = nullptr; // Store: value, Copy: source pointer, Memset: byte, Fmt: format
  unsigned arg = 0;                 // ApiOut, Escape: argument index
  std::string fn;                   // callee name
  std::vector<const llvm::Value *> args; // Fmt: values put into the buffer
  // byte ranges of the variable this writer is kept for (empty: everywhere it reaches)
  std::vector<std::pair<int64_t, int64_t>> only;
};

struct LocalInfo {
  std::string text;    // "local:<func>:<name>"
  int64_t fragOff = 0; // byte offset inside the source variable (SROA slices)
};

struct Bounds {
  int maxDepth = 8;
  int guardDepth = 2;
  int maxAlts = 16;
  int maxNodes = 400;
  int zeroRun = 4;
};

enum class Rel { None, Exact, Enclosing, Part };

// The index variable of a variable index step (see Step::var).
struct VarSpec {
  const llvm::Value *root = nullptr;
  std::string vid;      // name of an integer index
  bool ptrIv = false;   // a pointer that a loop advances: the name is ivPrefix + first element + ":" + step
  std::string ivPrefix;
  int64_t ivStep = 0;
};
// Which index variables stay on a value (the argument is Step::var).
using VarKeep = std::function<bool(const llvm::Value *)>;

class Engine {
public:
  Engine(llvm::Module &M, std::string modName, std::map<std::string, ApiSpec> apis, Bounds b);

  // --- set-up (index.cpp)
  void prepare();

  // --- indirect calls (index.cpp, design.md 3.3)
  // How the target of an indirect call is judged resolved:
  //   "exact"  every alternative of the callee pointer is a function constant or null
  //   "module" the same, after setting aside the alternatives that come through a
  //            parameter of a function that other modules may call, and writers
  //            whose extent is not known (scope maybe_enclosing); both are counted
  std::string indirectRule = "exact";
  struct IndirectCounts {
    uint64_t sites = 0;              // indirect call instructions
    uint64_t bound = 0;              // sites whose parameters were bound to a target
    uint64_t unresolved = 0;         // sites whose target set is not resolved
    uint64_t notAFunction = 0;       // ... with an alternative that is not a function or null
    uint64_t outsideCallers = 0;     // ... with an alternative through a parameter of a function other modules may call
    uint64_t unknownExtent = 0;      // ... with a writer of unknown extent
    uint64_t selfNotBound = 0;       // ... whose own argument is the written object and not every target is bound
    uint64_t noTargetBound = 0;      // ... resolved, but no target can be bound
    uint64_t writesNotPlaced = 0;    // ... reading the target from an object that has a write the analysis does not place
    uint64_t readOutside = 0;        // ... reading the target at a constant index outside its array
    uint64_t arity = 0;              // (site, target) pairs with another number of arguments
    uint64_t escapes = 0;            // (site, target) pairs whose target's address escapes elsewhere
    uint64_t unboundReach = 0;       // (site, target) pairs whose target a call that is not bound can reach
    uint64_t declared = 0;           // (site, target) pairs whose target is not defined in the module
    uint64_t setAside = 0;           // alternatives set aside by the rule "module"
    uint64_t passes = 0;             // index passes
    uint64_t notStable = 0;          // 1 when the bindings did not settle (none are kept)
    // receiver-selected callbacks (design.md 3.12): bound calls whose callee is read
    // from the object that one of their arguments points to
    uint64_t closedAlts = 0;         // target alternatives dropped: a parameter of a function no other module references
    uint64_t receiverSites = 0;
    uint64_t pinned = 0;             // (site, target) pairs whose receiver argument is pinned to rows
    uint64_t pinNotNeeded = 0;       // (site, target) pairs whose receiver designates no variable row
    uint64_t pinRefused = 0;         // (site, target) pairs left unpinned: the rows could not be shown
    std::map<std::string, uint64_t> pinRefusedBy; // reason -> pairs
  } ind;
  // A target of a receiver-selected callback bound with its receiver argument
  // pinned to the rows of the array whose callee field can hold it.
  struct Pin {
    unsigned arg = 0;
    PVs rows;
    std::string key; // identity of the rows (Bindings equality)
  };
  using PinKey = std::pair<const llvm::CallBase *, const llvm::Function *>;
  struct Bindings {
    std::map<const llvm::CallBase *, std::vector<const llvm::Function *>> targets;
    // every target is bound and no alternative was set aside: the call writes
    // only through its targets
    std::set<const llvm::CallBase *> complete;
    std::map<PinKey, Pin> pins;
    bool operator==(const Bindings &o) const {
      if (targets != o.targets || complete != o.complete || pins.size() != o.pins.size())
        return false;
      for (const auto &kv : pins) {
        auto it = o.pins.find(kv.first);
        if (it == o.pins.end() || it->second.arg != kv.second.arg || it->second.key != kv.second.key)
          return false;
      }
      return true;
    }
  };
  std::map<const llvm::CallBase *, std::vector<const llvm::Function *>> boundTargets;
  std::set<const llvm::CallBase *> boundAll; // Bindings::complete
  std::map<PinKey, Pin> pins;                // Bindings::pins
  std::map<PinKey, std::string> pinRefusals; // why a bound target was left unpinned (last count pass)
  const Pin *pinOf(const llvm::CallBase *CB, const llvm::Function *F, unsigned idx) const;

  // --- the build's closed world (symbols.cpp, design.md 3.12)
  struct ClosedWorld {
    bool known = false;          // the build's module set is known and contains this module
    std::string why;             // why it is not known
    uint64_t modules = 0;        // modules of the build
    uint64_t externalDefs = 0;   // external definitions of this module
    uint64_t internal = 0;       // ... that no other module defines or references
    std::set<std::string> elsewhere; // names other modules define or reference
    std::set<std::string> used;  // names whose closed-world status decided something
    std::set<std::string> namedOnly; // definitions kept open only because the build names them in a string
    std::set<std::string> stringsCutIn; // modules whose string scan was cut at a limit: every definition is named
  } closedWorld;
  bool loadBuildSymbols(const std::string &path, std::string &err);
  bool closedInternal(const llvm::GlobalValue *G);
  // Every caller of F is a call of the module: F is internal (closed world) and its
  // address is not taken (a pointer call may come from anywhere the address went).
  bool closedCallers(const llvm::Function *F) { return F && !F->hasAddressTaken() && closedInternal(F); }

  // --- member extent (member.cpp, design.md 5): a call to a function of another
  // module that receives the address of member X of an object reaches only X
  struct ParamType {
    std::set<std::string> names; // the C type the parameter points to
    int64_t size = 0;
  };
  struct ReachSum { // bytes a function accesses through a parameter, relative to the address it receives
    bool any = false;
    int64_t lo = 0, hi = 0;
    std::vector<std::pair<unsigned, int64_t>> hiArgs; // [off, off + argument k)
    struct Call {
      std::string fn;
      unsigned j = 0;
      int64_t off = 0, offHi = 0; // the callee receives the address plus a distance in [off, offHi]
      std::vector<std::tuple<unsigned, char, int64_t>> argmap;
    };
    std::vector<Call> calls;
    bool complete = false; // every use of the parameter was placed (hand-offs aside)
    std::string why;       // not complete: the first use that was not
    std::string handoff;   // the first use that hands the pointer on whole (empty: none)
    std::string copies;    // the received bytes leave the summary's sight: copied out, or a value read from them
                           // handed on (empty: not seen)
    std::string narrow;    // a value narrower than a pointer read from them is handed on (empty: not seen)
    std::vector<std::string> printed; // conversions to an integer that is only printed ("file:line printer")
    std::vector<std::string> printedReads; // values read as integers that are only printed ("file:line printer")
    std::vector<std::string> formatted; // conversions to an integer formatted into a buffer only printed (G3)
    // external functions of the summarised function's module whose code the summary used: another
    // definition of one of them in the build (defined by more than one module) makes the summary not shown
    std::vector<std::string> follows;
    // copies out of the received bytes of a length not known (site, distance range of the source), and
    // whether the summary is complete but for them (G2, design.md 5)
    std::vector<std::tuple<std::string, int64_t, int64_t>> lengths;
    bool completeButLengths = false;
  };
  struct BuildFn {
    std::string module;    // the module that defines it
    bool ambiguous = false; // defined by more than one module
    bool vararg = false;
    std::vector<std::optional<ParamType>> params; // one entry per fixed parameter
    std::map<unsigned, ReachSum> reach;
  };
  std::map<std::string, BuildFn> buildFns; // the external functions of the build
  // an external function of the module that another module of the build defines too: which definition a
  // call of the module reaches is not shown (as for a replaceable definition), so its code is not followed
  bool definedElsewhereToo(const llvm::Function &F) const {
    if (F.hasLocalLinkage())
      return false;
    auto it = buildFns.find(F.getName().str());
    return it != buildFns.end() && it->second.ambiguous;
  }
  // What the member-extent assumption does when the callee's code in the build is
  // not summarised completely (design.md 5): "not_applied" (nothing is shown: the
  // assumption is not applied), "handoff_applied" (a callee that only hands the
  // address on whole is covered by the assumption, since the code that gets it is
  // another module's code with the member's address; any other gap: not applied),
  // "applied" (only an access seen outside the member stops it).
  std::string memberUnsummarised = "not_applied";
  struct MemberUse {
    bool applied = false;
    bool visible = false; // the callee's code is in the build (its reach was checked)
    std::string why;      // not applied: why
    std::string detail;   // not applied because the callee's code could not be summarised: what was met
    std::string unsummarised; // applied over a gap in the callee's summary (by the rule): the gap
    Addr address;         // the address the call receives
    std::string akey;     // its key (with "+inside" for a pointer computed from it)
    std::set<unsigned> keptMembers; // writes: top-level members that keep the writer of unknown extent
    // writes: the writer of unknown extent stays on the whole variable past the member (not only on the kept
    // members): a pointer moved by a byte distance is written through in the module (finishKeptStays)
    bool keptRestMovedByBytes = false;
    Addr member;
    const llvm::CallBase *call = nullptr;
    unsigned arg = 0;
    std::string use;      // "writes" or "escape"
    int64_t bytes = 0;    // size of the member
    std::vector<std::string> printed; // the callee's conversions to an integer that is only printed
    std::vector<std::string> formatted; // the callee's conversions to an integer formatted into a buffer only printed
    int64_t messageSize = -1;  // the message size shown at the call for the copies of copies_by_size (G2)
    std::string messageSizeBy; // the set_by calls that set it
  };
  // (call, argument, use, address alternative): one entry per address the call may receive
  std::map<std::tuple<const llvm::CallBase *, unsigned, std::string, std::string>, MemberUse> memberUses;
  // When the bindings are decided again (distanceRerun), the judgments of the index
  // that was set aside: its member-extent refusals and the functions whose address
  // escaped on it (params.member_extent.discarded_pass, design.md 3.12)
  std::vector<MemberUse> discardedUses;
  std::map<std::string, std::string> discardedEscaped;
  // functions whose address escaped in the last decideIndirect, with the first reason met
  std::map<std::string, std::string> lastEscaped_;
  // C's type rule for reads the analysis does not place (G1, design.md 5): the reads of a value that is not
  // a pointer nor a character (a wider integer, a floating value) at an address not placed that were taken
  // not to read the bytes of an address held as a pointer, in the last decision ("file:line"), and in the
  // decision on the index set aside when the bindings were decided again
  std::set<std::string> typeRuleSites_, discardedTypeRule;
  // loads of such a type at an address not placed that the rule does not cover because they are not reads of C
  // (cRead: bytes a copy moved, a structure passed in registers), on the index used and on the one set aside
  std::set<std::string> typeRuleCopies_, discardedTypeRuleCopies;
  // whether the cell `size` bytes at byte `off` of the object obj is declared as a pointer, with no union on
  // the way (C's type rule then lets only a pointer or a character read its bytes)
  bool pointerCell(const llvm::Value *obj, int64_t off, int64_t size);
  // whether a union may be on the way to the `size` bytes at byte `off` of the variable obj (a global or a stack
  // object), by its debug type; true when the debug type is not there or cannot be followed (member.cpp)
  bool unionOnTheWay(const llvm::Value *obj, int64_t off, int64_t size);
  std::string lastEscapeWhy_; // the reason of the last addressEscapes that returned true
  void keepDiscarded();
  bool memberOf(const Addr &P, const llvm::CallBase *CB, unsigned arg, const char *use, Addr &X, int64_t &xsize,
                bool inside = false, const std::function<bool(const Addr &, int64_t)> *keptIn = nullptr);
  // whether the C type of member X may hold a pointer (debug type, else the IR type)
  bool memberMayHoldPointer(const Addr &X);
  bool memberPointerWalk(const Addr &X, bool inUnionOnly);
  // whether the build's code of fn is seen, through its parameter j, to access
  // bytes outside [lo, hi); what it could not summarise is collected
  bool seenOutside(const std::string &fn, unsigned j, int64_t lo, int64_t hi,
                   const std::vector<std::optional<int64_t>> &argv, int depth, std::string &other,
                   std::string &handoff, std::string &copies, std::string &narrow, std::vector<std::string> &printed,
                   std::vector<std::string> &printedReads,
                   std::vector<std::tuple<std::string, int64_t, int64_t>> *lengths = nullptr,
                   std::vector<std::string> *formatted = nullptr);
  // the model's message sizes; whether the size field of the message at H is shown to be set only by set_by
  // calls with constant sizes (the largest is `size`, the calls `by`), else why not (G2, design.md 5)
  MessageSizeModel msgSize;
  bool indexComplete_ = false; // the index of the writes is finished (the escape judgment, not addWrite)
  bool messageSizeShown(const llvm::CallBase *CB, const Addr &H, int64_t &size, std::string &by, std::string &why);
  // whether member X may hold a pointer in a union (a value narrower than a pointer read from it
  // may then be a pointer's bytes, design.md 5)
  bool memberMayHoldPointerInUnion(const Addr &X);

  // --- pointer layer (ptr.cpp)
  PVs evalPtr(const llvm::Value *V, Frame *fr, int rem);
  bool applyGEP(Addr &A, const llvm::GEPOperator *G);
  static bool followsDeclared(const llvm::DataLayout &DL, llvm::Type *T, const std::vector<Step> &path);
  // GEPs whose view the declared type of the variable does not reconcile (applyGEP): redone
  // from the variable by their constant byte distance, and not placed
  std::set<const llvm::GEPOperator *> viewsPlacedByDistance_, viewsNotPlaced_;
  // Index variables (ptr.cpp)
  VarSpec indexVar(const llvm::Value *idx);
  std::string ivPrefix(const llvm::PHINode *PN);
  // position of a block in its function: the <b> of a loop counter name and of `loops`
  unsigned blockOrd(const llvm::BasicBlock *BB);
  static std::string addrVarKey(const Addr &A);
  static bool stripAddr(Addr &A, const VarKeep &keep);
  void stripPVs(PVs &pvs, const VarKeep &keep);
  AVp stripAV(const AVp &a, const VarKeep &keep, bool deep = false);
  static bool avHasVars(const AV &a);
  VarKeep keepAcrossPhi(const llvm::PHINode *PN);
  static VarKeep keepOfCaller(const llvm::CallBase *CB, const llvm::Function *callee);
  const llvm::DominatorTree &domTree(const llvm::Function *F);
  bool addOffset(Addr &A, int64_t c);
  static std::vector<Step> canonPath(const std::vector<Step> &p);
  static bool staysInElements(const Addr &W, int64_t wsize);
  static bool constPath(const Addr &A);
  static bool indexOutside(const Addr &A);
  static int64_t pathOff(const Addr &A);
  std::string addrKey(const Addr &A) const;
  PBaseP globalBase(const llvm::GlobalVariable *GV);
  PBaseP localBase(const llvm::AllocaInst *AI);
  PBaseP derefBase(const Addr &loc, const llvm::Instruction *LI);
  PBaseP paramBase(const llvm::Function *F, unsigned idx, const std::string &cut = "");
  PBaseP retBase(const llvm::CallBase *CB, const std::string &cut = "");
  PBaseP opaqueBase(const std::string &why);
  bool pvsHaveParamOf(const PVs &pvs, const llvm::Function *F) const;
  bool addrHasParamOf(const Addr &A, const llvm::Function *F) const;

  // --- value layer (value.cpp)
  AVp eval(const llvm::Value *V, Frame *fr, int rem);
  AVp renderPVs(const PVs &pvs, Frame *fr, int rem);
  AVp addrAV(const Addr &A, Frame *fr, int rem);
  AVp loadAV(const Addr &A, llvm::Type *Ty, Frame *fr, int rem);
  AVp withPointee(const AVp &a, Frame *fr, int rem);
  AVp constAV(const llvm::Constant *C, int rem);
  AVp intAV(uint64_t v, unsigned bits) const;
  AVp intAV(const llvm::APInt &v) const;
  AVp strAV(const std::string &s) const;
  AVp fnAV(const llvm::Function *F) const;
  AVp unknownAV(const std::string &why, const std::string &cut = "") const;
  AVp paramLeaf(const llvm::Function *F, unsigned idx, const std::string &cut = "") const;
  AVp retAV(const llvm::CallBase *CB, const std::string &cut = "");
  AVp mkPhi(std::vector<AVp> alts);
  AVp mkBinop(const std::string &op, AVp l, AVp r, bool isUnsigned = false, unsigned bits = 0);
  const std::string &avKey(const AVp &a) const;
  const std::string &avKey0(const AVp &a) const;
  Site siteOf(const llvm::Instruction *I) const;
  const std::string &boundName() const { return kind_ == 0 ? kMaxDepth : kGuardDepth; }

  // --- writers (index.cpp)
  Rel relation(const WEvent &E, const Addr &R, int64_t rsize) const;
  bool extentAmbiguous(const WEvent &E) const;
  bool stringAt(const llvm::GlobalVariable *GV, int64_t off, std::string &out) const;

  // --- initializers (globals.cpp)
  AVp renderGlobalInit(const llvm::GlobalVariable *GV);
  AVp renderTableImage(const llvm::GlobalVariable *GV);
  AVp renderConst(const llvm::Constant *C);

  // --- call sites (sites.cpp)
  void emitApiCalls(std::string &out);
  void emitParamFlows(std::string &out);
  void emitFunctions(std::string &out);
  void emitCalls(std::string &out);
  void emitGlobals(std::string &out);
  void emitParams(std::string &out, const std::vector<std::string> &passes);
  void emitStores(std::string &out);

  // --- rendering (render.cpp)
  void putAV(std::string &o, const AV &a);
  void putLoc(std::string &o, const AV &a);
  void putSite(std::string &o, const Site &s) const;
  void putSrc(std::string &o, const Src &s);

  llvm::Module &M;
  const llvm::DataLayout &DL;
  std::string modName;
  std::map<std::string, ApiSpec> apis;
  Bounds B;
  BufferTransforms bufferTransforms;
  // functions whose calls are listed with the values of the given arguments, their guards and loops, without being
  // APIs (apis.json recorded_calls, design.md 3.14): the call stays an ordinary external call for every analysis
  std::map<std::string, std::vector<unsigned>> recordedCalls;

  // call graph facts
  std::map<const llvm::Function *, std::vector<const llvm::CallBase *>> callSites;
  std::set<const llvm::Function *> open; // callers outside the module are possible
  std::map<const llvm::AllocaInst *, LocalInfo> locals;
  std::map<const llvm::CallBase *, std::string> apiId;
  std::vector<const llvm::CallBase *> apiCalls;
  std::map<const llvm::Instruction *, unsigned> instOrd;
  std::map<std::string, std::vector<WEvent>> windex;
  // Writes through a pointer read from memory, by the cell's key with every
  // index written as a variable index (starKey).
  std::map<std::string, std::vector<WEvent>> windexStar;
  std::string starKey(const PBase &b) const;
  bool cellsMayMeet(const PBase &w, const PBase &r) const;
  uint64_t derefCellsGeneralised = 0; // rendered writers with cellMay

  // rendering side effects
  std::set<const llvm::GlobalVariable *> globalsSeen;
  std::map<std::string, uint64_t> cutCount; // bound name -> emitted truncation marks
  std::map<std::string, uint64_t> argsWithCut; // bound name -> API arguments carrying a mark
  uint64_t argCount = 0;
  // copy_from writers rendered with the whole source object for a read that
  // starts inside the copied bytes (Src::offsetLost)
  uint64_t copyOffsetLost = 0;
  // copy_from writers whose source row was taken from the row that is read
  // (a copy between two arrays whose rows advance together, Src::rowsPinned)
  uint64_t copyRowsPinned = 0;
  // api_out writers rendered with the key of the call that wrote the read location (Src::keyAt)
  uint64_t apiOutKeyAt = 0;
  // Parameters found as leaves of emitted API argument values.
  struct AvFlow {
    const llvm::Argument *param;
    unsigned call; // index in apiCalls
    unsigned arg;  // index in the API's argument list
  };
  std::vector<AvFlow> avFlows;
  static void paramLeaves(const AV &a, std::set<std::pair<std::string, unsigned>> &out);
  bool counting = false;
  // the depth cuts met while a recorded call is rendered (design.md 3.14): counted here, apart from bound_hits,
  // because nothing else is counted for those calls (params.recorded_call_cuts)
  std::map<std::string, uint64_t> recordedCallCuts;
  // the same for the guards of calls of functions of the module and for the guards of the stores that guard
  // operands read (design.md 3.10, params.call_guard_cuts and params.store_guard_cuts)
  std::map<std::string, uint64_t> callGuardCuts;
  std::map<std::string, uint64_t> storeGuardCuts;
  std::map<std::string, uint64_t> *cutSink = nullptr;
  bool renderVars = true;
  // Stores listed as writers inside guard operands (render.cpp gives them "sid").
  bool collectStores = false;
  std::map<const llvm::Instruction *, unsigned> storeIds;
  std::vector<const llvm::Instruction *> storeList;
  int kind() const { return kind_; }

  static const std::string kMaxDepth, kGuardDepth, kMaxAlts, kMaxNodes;

private:
  PVs computePtr(const llvm::Value *V, Frame *fr, int rem);
  PVs paramPtr(const llvm::Argument *A, Frame *fr, int rem);
  PVs callPtr(const llvm::CallBase *CB, Frame *fr, int rem);
  void limitPVs(PVs &pvs);
  AVp computeVal(const llvm::Value *V, Frame *fr, int rem);
  AVp paramVal(const llvm::Argument *A, Frame *fr, int rem);
  AVp callVal(const llvm::CallBase *CB, Frame *fr, int rem);
  AVp baseAVof(const Addr &A, Frame *fr, int rem);
  void keyAt(const llvm::CallBase *CB, unsigned outArg, const Addr &A, int rem,
             std::vector<std::pair<unsigned, AVp>> &out);
  void collectFrom(const Addr &A, llvm::Type *readTy, int64_t rsize, Frame *fr, int rem,
                   std::vector<Src> &out, std::string &cut);
  AVp initAt(const llvm::GlobalVariable *GV, const Addr &A, llvm::Type *readTy, int rem);
  Frame *keepFrame(const llvm::Function *F);
  int memoTag(int rem) const { return rem * 2 + kind_; }
  void collectLocals(const llvm::Function &F);
  void buildIndex(const Bindings &bound);
  void resetEvaluation();
  struct TargetScan;
  void scanTarget(const AV &a, const llvm::CallBase *site, TargetScan &ts, int depth);
  // Writes whose place the analysis does not determine (design.md 3.12, item 4 of the known gaps in
  // 3.10): their destination is pointer arithmetic not read, a pointer made from an integer, the result
  // of a call through a pointer, a parameter or call alternative cut at the depth bound, or a step by a
  // byte index over an object that is not an array of bytes. Pass 4 does not see them where they may
  // land; a call that reads its target from an object such a write may hit is not bound
  // (unresolved_by_reason.writes_not_placed). `objects`: objects the destination is derived from
  // (pointerObjects); `anywhere`: writes through pointers whose object is not known (read from memory,
  // made from an integer, the result of a call, other modules' pointers), which may hit an object whose
  // address is kept in memory or converted to an integer.
  struct UnplacedWrites {
    std::map<const llvm::Value *, std::vector<std::string>> objects; // object -> write sites
    std::vector<std::string> anywhere;                               // write sites
    uint64_t writes = 0;
    uint64_t byCalls = 0;   // ... made by a call given the address (a function with no code here, a model API)
    uint64_t byteSteps = 0; // ... by a byte index over an object that is not an array of bytes
    uint64_t throughLoaded = 0; // ... through a pointer read from memory (indexed under the cell it was read from)
    uint64_t pastMember = 0;    // ... of a known size running past the member or element its address designates
    uint64_t lengthNotKnown = 0; // ... copies, fills and strings of a length not known into less than a whole object
    uint64_t outsideArray = 0;   // ... at an address with a constant index outside its array (indexOutside)
    // ... through a pointer whose object is not known that is moved by a byte distance on the way (byteMoved):
    // it may reach anywhere in a variable whose addresses are kept in memory, not only the kept members
    // ... and through any pointer whose object is not known when such a moved pointer, or its integer, is
    // stored in memory (movedStores): it may be read back before the write
    std::vector<std::string> movedByBytes; // write sites
    std::vector<std::string> movedStores;  // the stores of moved pointers (or their integers)
    std::vector<std::string> movedOwn;     // the writes whose own address is so moved (byteMoved)
  } unplaced;
  // every write of the index (addWrite): the instruction, its destination pointer, and whether it is made by a
  // call given the address (a model API's out argument, a function with no code in the module)
  struct WriteDst {
    const llvm::Instruction *inst;
    const llvm::Value *ptr;
    bool call;
  };
  std::vector<WriteDst> writeDsts_;
  void collectUnplacedWrites();
  void pointerObjects(const llvm::Value *P, std::set<const llvm::Value *> &objs, bool &anywhere);
  void byteStepObjects(const llvm::Value *D, std::set<const llvm::Value *> &over);
  bool byteMoved(const llvm::Value *P, bool fromInteger = false);
  void movedStores(std::vector<std::string> &sites);
  static std::vector<const llvm::Value *> storedValues(const llvm::Instruction *I);
  bool pastMember(const Addr &A, int64_t size) const;
  // the module's calls through a pointer (memoized; pointerObjects, byteStepObjects)
  const std::vector<const llvm::CallBase *> &callsThroughPointers();
  std::vector<const llvm::CallBase *> viaPointerCalls_;
  bool viaPointerListed_ = false;
  bool unplacedMayHit(const llvm::Value *O, int64_t field);
  Bindings decideIndirect(bool count);
  bool addressEscapes(const llvm::Function *F);
  // calls through a pointer whose targets are resolved, none set aside, all defined (addressEscapes)
  std::map<const llvm::CallBase *, std::vector<const llvm::Function *>> knownTargets_;
  bool mayLoadFunction(const llvm::LoadInst *LI, const llvm::Function *F);
  // receiver-selected callbacks (index.cpp)
  bool receiverOf(const llvm::CallBase *CB, unsigned &arg, int64_t &fieldOff) const;
  bool receiverUnshown(const llvm::CallBase *CB) const;
  int cellMayHold(const Addr &C, const llvm::Function *F, std::string &why, int depth);
  bool cellAt(const PBaseP &base, int64_t off, Addr &out);
  bool pinReceiver(const llvm::CallBase *CB, unsigned arg, int64_t fieldOff, const llvm::Function *F, Pin &pin,
                   std::string &why);
  void collectWrites(const llvm::Function &F);
  // Writers narrowed by the member-extent assumption while addresses into the variable are kept in memory
  // (addWrite): the writer of unknown extent stays on the kept members; when the index has a write through a
  // pointer moved by a byte distance (unplaced.movedByBytes, design.md 3.12), on the whole variable past the
  // member instead (finishKeptStays, at the end of buildIndex).
  struct KeptStay {
    std::string key;    // windex key of the variable
    size_t at;          // index of the writer kept for the kept members in windex[key], or npos
    WEvent e;           // the write (for a writer added here)
    Addr a;             // the address the call receives
    int64_t xsize = 0;  // the member's size
    const llvm::GlobalVariable *gv = nullptr;
    std::tuple<const llvm::CallBase *, unsigned, std::string, std::string> use; // memberUses key
    std::set<unsigned> fields; // the kept members
  };
  std::vector<KeptStay> keptStays_;
  void finishKeptStays();
  struct Kept {
    bool whole = false;
    bool distance = false; // whole because of a distance from a pointer outside the variable
    std::set<unsigned> fields; // top-level members of the variable
  };
  const Kept &keptMembers(const llvm::GlobalVariable *GV);
  bool topMembers(const Addr &A, std::set<unsigned> &out, bool pastEnd = false) const;
  std::map<const llvm::GlobalVariable *, Kept> keptMemo_;
  // The other side of a pointer distance (addressEscapes, keptMembers): whether
  // every value it can take is shown to point into an object `holder` accepts.
  bool distanceSideInside(const llvm::Value *V, const std::function<bool(const llvm::Value *)> &holder,
                          const std::set<const llvm::Value *> &reached, std::set<const llvm::Value *> &met);
  // A parameter of a function whose address is taken and that is not bound yet
  // is taken as a pointer into the object when the forward walk reached it; the
  // index that is used must not rely on that (buildIndex counts it; prepare
  // builds the index again without it when it does).
  bool distanceOptimistic_ = true;
  uint64_t distanceOptimisticUsed_ = 0;
public:
  // limits recorded in params.limits with their hits (design.md 8); each cuts toward "not shown"
  static constexpr size_t kKeptValues = 4096;  // values followed per variable (keptMembers)
  static constexpr size_t kDistanceSideValues = 4096; // values followed on the other side of a distance
  static constexpr int kIndexPasses = 4;       // decisions of the bindings before they count as not settled
  static constexpr int kFnMentionDepth = 32;   // value depth read for whether a value may be a function's address
  static constexpr int kHolderMentionDepth = 32; // value depth read for whether a value may point into a holder
  static constexpr int kSameAddressDepth = 8;  // address computations compared to show two pointers are one
  static constexpr int kOffsetZeroDepth = 16;  // levels of the types at offset 0 of a variable (member extent)
  static constexpr int kMemberPathRounds = 8;  // arrays stepped out of to find the member an address is in
  static constexpr int kTypedefDepth = 32;     // typedefs and qualifiers followed for the names of a type
  static constexpr int kFnOffsetsDepth = 16;   // constant nesting read for a function's address
  static constexpr size_t kFnOffsetsCount = 256; // places of a function's address in one constant
  static constexpr int kDeferredValues = 256;  // values followed for a pointer passed to another module
  static constexpr int kRowCopyDepth = 4;      // row copies followed to pin a receiver
  static constexpr uint64_t kReceiverRows = 4096; // rows of a receiver array
  static constexpr int kMemberCallDepth = 8;   // calls of other modules' code followed for the member extent
  static constexpr int kTargetDepth = 32;      // value depth read for a callee pointer
  static constexpr int kPointerTypeDepth = 32; // type depth followed to see whether a type holds a pointer
  // type and value walks that were numbers in the code (recorded in params.limits with their hits, design.md 8)
  static constexpr int kFirstMemberViewDepth = 32; // first members descended to the type a GEP looks at
  static constexpr int kByteArraySearchDepth = 32; // levels at offset 0 searched for an array of the step's size
  static constexpr int kFirstMemberCharsDepth = 32; // first members descended to a char array (a string read)
  static constexpr int kStringTypeDepth = 64;      // type levels walked to the char array of a string in an initializer
  static constexpr int kInitializerPointerDepth = 16; // constant nesting read for whether an initializer holds a pointer
  static constexpr int kPlainBaseReads = 8;        // pointer reads followed back to a variable for a written cell
  static constexpr unsigned kStoreGapBlocks = 16;  // blocks between two dominators read for a store's gap conditions
  // functions whose address escapes because a pointer into a holding object is
  // subtracted from a pointer that is not one (addressEscapes)
  std::set<const llvm::Function *> distanceEscapes;
  // the bindings were decided again without taking parameters of functions not
  // bound as pointers into the object (distanceOptimistic_), 0 or 1
  uint64_t distanceRerun = 0;
private:
  void addWrite(WEvent E, const llvm::Value *ptr);

  int kind_ = 0; // 0: API arguments (max_depth), 1: guards and result tests (guard_depth)
  friend struct KindScope;

  std::map<MemoKey, PVs> memoPV_;
  std::map<MemoKey, AVp> memoAV_;
  std::map<std::string, AVp> memoLoad_;
  std::set<std::pair<const llvm::Value *, Frame *>> inProgPV_, inProgAV_;
  std::set<std::string> inProgLoad_;
  std::set<std::pair<const llvm::Function *, unsigned>> inProgParam_;
  std::set<const llvm::Function *> foldStack_;
  std::map<const llvm::Function *, std::unique_ptr<Frame>> keepFrames_;
  std::map<const llvm::Function *, std::unique_ptr<llvm::DominatorTree>> domTrees_;
  std::map<const llvm::BasicBlock *, unsigned> blockOrd_;
  uint64_t cycleCuts_ = 0;
  uint64_t opaqueSeq_ = 0;
};

struct KindScope {
  Engine &E;
  int saved;
  KindScope(Engine &e, int k) : E(e), saved(e.kind_) { E.kind_ = k; }
  ~KindScope() { E.kind_ = saved; }
};

// One module's external definitions and references (symbols.cpp)
// Functions the reach summaries take from the model (design.md 5): message and log printing functions (name ->
// format argument), functions that format into a buffer (name -> destination, format) and functions that only
// read the strings they get (name -> those arguments)
struct PrintModel {
  std::map<std::string, unsigned> printers;
  std::map<std::string, std::pair<unsigned, unsigned>> formatters;
  std::map<std::string, std::set<unsigned>> readOnly;
};
void writeModuleSymbols(const llvm::Module &M, const std::string &modName, const PrintModel &pm, std::string &o);

// JSON helpers (render.cpp)
void jsonStr(std::string &o, llvm::StringRef s);
std::string cleanFile(llvm::StringRef f);

} // namespace resdep
