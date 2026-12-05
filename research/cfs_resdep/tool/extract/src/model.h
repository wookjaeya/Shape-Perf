// Data model of the extractor: locations, abstract values and their sources.
// The JSON forms are fixed by docs/design.md sections 3.3-3.5.
#pragma once

#include <cstdint>
#include <memory>
#include <set>
#include <string>
#include <vector>

namespace llvm {
class AllocaInst;
class CallBase;
class Function;
class GlobalVariable;
class Instruction;
class Type;
class Value;
} // namespace llvm

namespace resdep {

struct Site {
  std::string file;
  unsigned line = 0;
  unsigned col = 0;
};

// One step of a location path.
struct Step {
  enum Kind : uint8_t { Field, Index, Any, Offset } kind = Field;
  int64_t n = 0;      // field number, element index or byte offset
  int64_t delta = 0;  // bytes added by this step (Any: 0)
  int64_t stride = 0; // Index/Any: element size in bytes
  uint64_t count = 0; // Index/Any: number of elements when known, else 0
  // Any: the SSA value the index is (an instruction or an argument), when the
  // step selects exactly the element of that number, and its emitted name.
  const llvm::Value *var = nullptr;
  std::string vid;
};

struct Addr;
using AddrP = std::shared_ptr<const Addr>;

// What a location path starts from.
struct PBase {
  enum Kind : uint8_t { Global, Local, Deref, Param, Ret, Opaque } kind = Opaque;
  const llvm::GlobalVariable *gv = nullptr; // Global
  const llvm::AllocaInst *ai = nullptr;     // Local
  AddrP ptrLoc;                             // Deref: location the pointer was read from
  const llvm::Instruction *inst = nullptr;  // Deref: the load, Ret: the call
  const llvm::Function *fn = nullptr;       // Param
  unsigned idx = 0;                         // Param
  std::string text;                         // Local: "local:<func>:<name>", Opaque: reason
  std::string cut;                          // bound that stopped the resolution, if any
  std::string key;                          // structural identity
};
using PBaseP = std::shared_ptr<const PBase>;

// An address: base plus typed path. `path` keeps every step the IR showed;
// the emitted form drops trailing zero-offset steps (see canonPath).
struct Addr {
  PBaseP base;
  std::vector<Step> path;
  llvm::Type *curTy = nullptr; // type of the object the path designates, when known
};

struct AV;
using AVp = std::shared_ptr<const AV>;

// One writer of a location.
struct Src {
  enum Kind : uint8_t { Init, Store, ApiOut, Fmt, BoundedString, CopyFrom, PassedTo } kind = Store;
  AVp value;              // Init, Store, CopyFrom
  std::string text;       // ApiOut: call id, Fmt: format string, PassedTo: callee
  bool hasFmt = false;    // Fmt: the format string is a known constant
  std::string fn;         // library function that wrote (strncpy, memcpy, memset, ...)
  int arg = -1;           // ApiOut, PassedTo
  std::vector<AVp> args;  // Fmt
  Site site;
  bool hasSite = false;
  const char *scope = nullptr; // "enclosing" or "part" when the write is not exactly the read location
  // Store that hits the read location exactly and whose destination has index
  // variables: the destination path and the function of the store.
  std::vector<Step> dst;
  std::string dstVars;
  std::string inFn;
  const llvm::Instruction *inst = nullptr; // Store: the store instruction, PassedTo: the call
  // CopyFrom: the value is the whole source object although the read starts
  // inside the copied bytes (the distance into the source is not known).
  bool offsetLost = false;
  // CopyFrom: a copy from rows of a source array into the rows of the array that
  // is read, with the two variable indexes equal in every copy (one loop counter,
  // or two counters of one loop that start and advance alike): the read of row r
  // sees row r of the source only.
  bool rowsPinned = false;
  // Written through a pointer read from another cell that may be the cell the
  // read went through (a variable index against a constant one): a possible
  // writer, never a certain one.
  bool cellMay = false;
  // ApiOut: the call's key arguments (index, value) for the call that wrote the
  // read location, when the out argument is a parameter of the call's function
  // plus a constant offset (that parameter then pointed to the read location
  // minus the offset); only those that differ from the call's own arguments.
  std::vector<std::pair<unsigned, AVp>> keyAt;
};

struct AV {
  enum Kind : uint8_t {
    Int, Str, Fn, AddrK, Load, Param, Ret, Binop, Phi, Unknown, Struct, Array, Zeros
  } k = Unknown;
  uint64_t v = 0;     // Int: zero-extended value
  unsigned bits = 0;  // Int, Load (integer loads)
  std::string s;      // Str value, Fn name, Unknown reason, Binop op, Ret callee, Param function
  unsigned index = 0; // Param
  AddrP addr;         // AddrK, Load
  AVp baseAV;         // AddrK, Load: rendered base when the base is a value
  bool hasFrom = false;
  std::vector<Src> from;
  Site site;           // Ret
  bool hasSite = false;
  std::string apiCall; // Ret: id of the API call record
  bool isUnsigned = false; // Binop comparison with an unsigned predicate
  std::vector<AVp> kids;   // Binop (2), Phi, Struct fields, Array elements
  std::vector<std::string> names; // Struct: field names from debug info
  uint64_t n = 0;      // Zeros: elements covered, Array: length, Str: buffer length (0 = not a buffer)
  uint64_t bytes = 0;  // Zeros
  std::string cut;     // bound that truncated this node, if any
  unsigned trunc = 0;  // guard operands: the value is cut to this many bits (a trunc of a value that is not constant)
  unsigned size = 1;   // number of nodes in this tree
  std::vector<const llvm::Function *> pf; // functions whose parameters appear as leaves
  mutable std::string keyCache;
  mutable std::string keyCache0; // the same without index variables
  mutable int8_t vars = -1;      // index variables outside the writers: unknown, no, yes
};

} // namespace resdep
