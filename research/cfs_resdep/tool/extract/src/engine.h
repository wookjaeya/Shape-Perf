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
#include <map>
#include <set>
#include <string>
#include <utility>
#include <vector>

namespace resdep {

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
};
// Arguments of a NUL-terminated bounded string copy with an optional fallback.
struct BufferTransform {
  unsigned dst, src, fallback, dstSize, srcSize;
};
using BufferTransforms = std::map<std::string, BufferTransform>;

struct ApiSpec {
  std::vector<ApiArg> args;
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
    uint64_t arity = 0;              // (site, target) pairs with another number of arguments
    uint64_t escapes = 0;            // (site, target) pairs whose target's address escapes elsewhere
    uint64_t unboundReach = 0;       // (site, target) pairs whose target a call that is not bound can reach
    uint64_t declared = 0;           // (site, target) pairs whose target is not defined in the module
    uint64_t setAside = 0;           // alternatives set aside by the rule "module"
    uint64_t passes = 0;             // index passes
    uint64_t notStable = 0;          // 1 when the bindings did not settle (none are kept)
  } ind;
  struct Bindings {
    std::map<const llvm::CallBase *, std::vector<const llvm::Function *>> targets;
    // every target is bound and no alternative was set aside: the call writes
    // only through its targets
    std::set<const llvm::CallBase *> complete;
    bool operator==(const Bindings &o) const { return targets == o.targets && complete == o.complete; }
  };
  std::map<const llvm::CallBase *, std::vector<const llvm::Function *>> boundTargets;
  std::set<const llvm::CallBase *> boundAll; // Bindings::complete

  // --- pointer layer (ptr.cpp)
  PVs evalPtr(const llvm::Value *V, Frame *fr, int rem);
  bool applyGEP(Addr &A, const llvm::GEPOperator *G);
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
  // Parameters found as leaves of emitted API argument values.
  struct AvFlow {
    const llvm::Argument *param;
    unsigned call; // index in apiCalls
    unsigned arg;  // index in the API's argument list
  };
  std::vector<AvFlow> avFlows;
  static void paramLeaves(const AV &a, std::set<std::pair<std::string, unsigned>> &out);
  bool counting = false;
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
  Bindings decideIndirect(bool count);
  bool addressEscapes(const llvm::Function *F);
  // calls through a pointer whose targets are resolved, none set aside, all defined (addressEscapes)
  std::map<const llvm::CallBase *, std::vector<const llvm::Function *>> knownTargets_;
  bool mayLoadFunction(const llvm::LoadInst *LI, const llvm::Function *F);
  void collectWrites(const llvm::Function &F);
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

// JSON helpers (render.cpp)
void jsonStr(std::string &o, llvm::StringRef s);
std::string cleanFile(llvm::StringRef f);

} // namespace resdep
