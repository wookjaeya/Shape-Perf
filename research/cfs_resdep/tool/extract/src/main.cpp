// resdep-extract: reads one module's bitcode and writes facts/<module>.json
// (docs/design.md sections 3.2-3.5).
#include "engine.h"

#include "llvm/ADT/StringExtras.h"
#include "llvm/IR/InstIterator.h"
#include "llvm/IR/IntrinsicInst.h"
#include "llvm/IR/LLVMContext.h"
#include "llvm/IR/PassManager.h"
#include "llvm/IR/Verifier.h"
#include "llvm/IRReader/IRReader.h"
#include "llvm/Passes/PassBuilder.h"
#include "llvm/Support/JSON.h"
#include "llvm/Support/FileSystem.h"
#include "llvm/Support/MemoryBuffer.h"
#include "llvm/Support/Path.h"
#include "llvm/Support/SHA256.h"
#include "llvm/Support/SourceMgr.h"
#include "llvm/Support/raw_ostream.h"
#include "llvm/Transforms/Scalar/SROA.h"
#include "llvm/Transforms/Utils/Mem2Reg.h"

#include <cstdlib>
#include <cstring>
#include <fstream>

using namespace llvm;
using namespace resdep;

static const char *kVersion = "0.1.0";

static int usage(const char *argv0) {
  errs() << "usage: " << argv0
         << " --module <name> --apis <apis.json> --in <module.bc> --out <facts.json>\n"
            "       [--max-depth N] [--guard-depth N] [--max-alts N] [--max-nodes N]"
            " [--zero-run N] [--indirect-target-rule exact|module] [--build-symbols <file>]\n"
            "       [--member-extent-unsummarised not_applied|handoff_applied|applied]\n"
            "       " << argv0
         << " --list-symbols --module <name> --in <module.bc> --out <symbols.json> [--apis <apis.json>]\n";
  return 2;
}

static bool loadApis(const std::string &path, std::map<std::string, ApiSpec> &apis,
                     BufferTransforms &transforms, PrintModel &pm, MessageSizeModel *msgSize = nullptr,
                     std::map<std::string, std::vector<unsigned>> *recorded = nullptr) {
  std::map<std::string, unsigned> &printers = pm.printers;
  auto buf = MemoryBuffer::getFile(path);
  if (!buf) {
    errs() << "cannot read " << path << "\n";
    return false;
  }
  auto parsed = json::parse((*buf)->getBuffer());
  if (!parsed) {
    errs() << path << ": " << toString(parsed.takeError()) << "\n";
    return false;
  }
  const json::Object *root = parsed->getAsObject();
  if (!root) {
    errs() << path << ": top level must be an object\n";
    return false;
  }
  for (const auto &kv : *root) {
    const json::Object *spec = kv.second.getAsObject();
    if (!spec)
      continue; // entries that are not API objects (comments) are ignored
    if (kv.first == "format_functions" || kv.first == "read_only_functions") {
      // functions that format into a buffer, and functions that only read strings (design.md 5, G3)
      for (const auto &entry : *spec) {
        const auto *t = entry.second.getAsObject();
        if (!t) {
          errs() << path << ": invalid " << kv.first << " entry " << entry.first << "\n";
          return false;
        }
        if (kv.first == "format_functions") {
          auto d = t->getInteger("destination"), f = t->getInteger("format");
          if (!d || !f || *d < 0 || *f < 0) {
            errs() << path << ": invalid format function " << entry.first << "\n";
            return false;
          }
          pm.formatters[entry.first.str()] = {(unsigned)*d, (unsigned)*f};
        } else if (const json::Array *a = t->getArray("args")) {
          for (const json::Value &x : *a)
            if (auto n = x.getAsInteger(); n && *n >= 0)
              pm.readOnly[entry.first.str()].insert((unsigned)*n);
        }
      }
      continue;
    }
    if (kv.first == "message_size") {
      // the size field of a message header (design.md 5): used by the member-extent judgment
      if (msgSize) {
        msgSize->known = true;
        msgSize->fieldOffset = spec->getInteger("field_offset").value_or(-1);
        msgSize->fieldBytes = spec->getInteger("field_bytes").value_or(0);
        msgSize->sizeOffset = spec->getInteger("size_offset").value_or(0);
        msgSize->fieldMax = spec->getInteger("field_max").value_or(0);
        if (msgSize->fieldOffset < 0 || (msgSize->fieldBytes != 1 && msgSize->fieldBytes != 2 && msgSize->fieldBytes != 4)) {
          errs() << path << ": invalid message_size\n";
          return false;
        }
        if (const json::Object *sb = spec->getObject("set_by"))
          for (const auto &e : *sb)
            if (const json::Object *o = e.second.getAsObject())
              msgSize->setBy[e.first.str()] = {(unsigned)o->getInteger("message_arg").value_or(0),
                                                (unsigned)o->getInteger("size_arg").value_or(0)};
        if (const json::Object *cb = spec->getObject("copies_by_size"))
          for (const auto &e : *cb)
            if (const json::Object *o = e.second.getAsObject()) {
              MessageSizeModel::Copier c;
              c.messageArg = (unsigned)o->getInteger("message_arg").value_or(0);
              c.readsOnly = o->getBoolean("reads_only").value_or(false);
              if (const json::Array *a = o->getArray("sites"))
                for (const json::Value &x : *a)
                  if (auto s = x.getAsString())
                    c.sites.insert(s->str());
              msgSize->copiesBySize[e.first.str()] = std::move(c);
            }
      }
      continue;
    }
    if (kv.first == "recorded_calls") {
      // calls listed with the values of some arguments, not APIs (design.md 3.14)
      for (const auto &entry : *spec) {
        const auto *t = entry.second.getAsObject();
        const json::Array *a = t ? t->getArray("args") : nullptr;
        if (!a) {
          errs() << path << ": invalid recorded call " << entry.first << "\n";
          return false;
        }
        std::vector<unsigned> idx;
        for (const json::Value &x : *a) {
          auto n = x.getAsInteger();
          if (!n || *n < 0 || *n > INT32_MAX) {
            errs() << path << ": invalid argument index of recorded call " << entry.first << "\n";
            return false;
          }
          idx.push_back(static_cast<unsigned>(*n));
        }
        if (recorded)
          (*recorded)[entry.first.str()] = std::move(idx);
      }
      continue;
    }
    if (kv.first == "print_functions") {
      // message and log printing functions: the index of the format argument; the
      // arguments after it are only formatted (design.md 5, the reach summaries)
      for (const auto &entry : *spec) {
        const auto *t = entry.second.getAsObject();
        auto n = t ? t->getInteger("format") : std::nullopt;
        if (!n || *n < 0 || static_cast<uint64_t>(*n) > UINT32_MAX) {
          errs() << path << ": invalid print function " << entry.first << "\n";
          return false;
        }
        printers[entry.first.str()] = static_cast<unsigned>(*n);
      }
      continue;
    }
    if (kv.first == "buffer_transforms") {
      for (const auto &entry : *spec) {
        const auto *t = entry.second.getAsObject();
        BufferTransform indices{};
        auto read = [&](StringRef key, unsigned &dst) {
          auto n = t ? t->getInteger(key) : std::nullopt;
          if (!n || *n < 0 || static_cast<uint64_t>(*n) > UINT32_MAX)
            return false;
          dst = static_cast<unsigned>(*n);
          return true;
        };
        if (!read("dst", indices.dst) || !read("src", indices.src) ||
            !read("default", indices.fallback) || !read("dst_size", indices.dstSize) ||
            !read("src_size", indices.srcSize)) {
          errs() << path << ": invalid bounded string transform for " << entry.first << "\n";
          return false;
        }
        transforms.emplace(entry.first.str(), indices);
      }
      continue;
    }
    ApiSpec s;
    if (const json::Array *args = spec->getArray("args")) {
      for (const json::Value &v : *args) {
        const json::Object *a = v.getAsObject();
        if (!a)
          continue;
        auto idx = a->getInteger("index");
        auto role = a->getString("role");
        if (!idx || !role) {
          errs() << path << ": " << kv.first.str() << ": argument needs index and role\n";
          return false;
        }
        ApiArg arg;
        arg.index = *idx;
        arg.role = role->str();
        if (auto via = a->getString("via"))
          arg.via = via->str();
        if (const json::Value *ev = a->get("extent_arg")) {
          auto ext = ev->getAsInteger();
          if (!ext || *ext < 0 || *ext > INT32_MAX || *ext == *idx) {
            errs() << path << ": " << kv.first.str() << ": extent_arg must name another argument\n";
            return false;
          }
          arg.extentArg = static_cast<int>(*ext);
        }
        s.args.push_back(arg);
      }
    }
    std::sort(s.args.begin(), s.args.end(),
              [](const ApiArg &x, const ApiArg &y) { return x.index < y.index; });
    apis[kv.first.str()] = std::move(s);
  }
  return true;
}

static int writeOut(const std::string &outPath, const std::string &out) {
  std::error_code EC;
  // Module names may contain '/' (tables/<name>): create the directory.
  StringRef outDir = sys::path::parent_path(outPath);
  if (!outDir.empty())
    if ((EC = sys::fs::create_directories(outDir))) {
      errs() << "cannot create " << outDir << ": " << EC.message() << "\n";
      return 1;
    }
  raw_fd_ostream os(outPath, EC);
  if (EC) {
    errs() << "cannot write " << outPath << ": " << EC.message() << "\n";
    return 1;
  }
  os << out;
  return 0;
}

int main(int argc, char **argv) {
  std::string modName, apisPath, inPath, outPath;
  std::string indirectRule = "exact";
  std::string buildSymbols;
  std::string memberUnsummarised = "not_applied";
  bool listSymbols = false;
  Bounds B;
  for (int i = 1; i < argc; ++i) {
    std::string a = argv[i];
    auto next = [&]() -> const char * { return i + 1 < argc ? argv[++i] : nullptr; };
    const char *v = nullptr;
    if (a == "--module" && (v = next()))
      modName = v;
    else if (a == "--apis" && (v = next()))
      apisPath = v;
    else if (a == "--in" && (v = next()))
      inPath = v;
    else if (a == "--out" && (v = next()))
      outPath = v;
    else if (a == "--max-depth" && (v = next()))
      B.maxDepth = std::atoi(v);
    else if (a == "--guard-depth" && (v = next()))
      B.guardDepth = std::atoi(v);
    else if (a == "--max-alts" && (v = next()))
      B.maxAlts = std::atoi(v);
    else if (a == "--max-nodes" && (v = next()))
      B.maxNodes = std::atoi(v);
    else if (a == "--zero-run" && (v = next()))
      B.zeroRun = std::atoi(v);
    else if (a == "--indirect-target-rule" && (v = next()))
      indirectRule = v;
    else if (a == "--member-extent-unsummarised" && (v = next()))
      memberUnsummarised = v;
    else if (a == "--build-symbols" && (v = next()))
      buildSymbols = v;
    else if (a == "--list-symbols")
      listSymbols = true;
    else
      return usage(argv[0]);
  }
  if (modName.empty() || inPath.empty() || outPath.empty() || (apisPath.empty() && !listSymbols))
    return usage(argv[0]);
  if (B.maxDepth < 1 || B.guardDepth < 0 || B.maxAlts < 1 || B.maxNodes < 1 || B.zeroRun < 1) {
    errs() << "bounds must be positive\n";
    return 2;
  }
  if (indirectRule != "exact" && indirectRule != "module") {
    errs() << "--indirect-target-rule must be exact or module\n";
    return 2;
  }
  if (memberUnsummarised != "not_applied" && memberUnsummarised != "handoff_applied" &&
      memberUnsummarised != "applied") {
    errs() << "--member-extent-unsummarised must be not_applied, handoff_applied or applied\n";
    return 2;
  }

  std::map<std::string, ApiSpec> apis;
  BufferTransforms transforms;
  PrintModel printModel;
  MessageSizeModel msgSize;
  std::map<std::string, std::vector<unsigned>> recordedCalls;
  if (!apisPath.empty() && !loadApis(apisPath, apis, transforms, printModel, &msgSize, &recordedCalls))
    return 1;

  auto inBuf = MemoryBuffer::getFile(inPath);
  if (!inBuf) {
    errs() << "cannot read " << inPath << "\n";
    return 1;
  }
  StringRef raw = (*inBuf)->getBuffer();
  auto digest = SHA256::hash(
      ArrayRef<uint8_t>(reinterpret_cast<const uint8_t *>(raw.data()), raw.size()));
  std::string sha = toHex(digest, /*LowerCase=*/true);

  LLVMContext Ctx;
  SMDiagnostic Err;
  std::unique_ptr<Module> M = parseIR((*inBuf)->getMemBufferRef(), Err, Ctx);
  if (!M) {
    Err.print(argv[0], errs());
    return 1;
  }

  // The reads, conversions and arithmetic of C, tagged before the passes (engine.h, cRead,
  // cOp): the loads the passes make from copies, and the casts and shifts they make from
  // stores read back as another type, are left without the tag. The reads of a bit-field's
  // storage unit are tagged too (bitFieldRead), while the debug types of the variables a
  // pointer is read from are still there.
  {
    MDNode *tag = MDNode::get(Ctx, {});
    for (Function &F : *M)
      for (Instruction &I : instructions(F)) {
        if (isa<CastInst>(I) || isa<BinaryOperator>(I) || isa<UnaryOperator>(I)) {
          I.setMetadata(kCOpTag, tag);
          continue;
        }
        auto *LI = dyn_cast<LoadInst>(&I);
        if (!LI || LI->getType()->isAggregateType())
          continue;
        bool inRegisters = false; // passed without noundef: a structure clang passes in registers
        for (const Use &U : LI->uses())
          if (const auto *CB = dyn_cast<CallBase>(U.getUser());
              CB && !isa<IntrinsicInst>(CB) && CB->isArgOperand(&U) &&
              !CB->paramHasAttr(CB->getArgOperandNo(&U), Attribute::NoUndef))
            inRegisters = true;
        if (!inRegisters)
          LI->setMetadata(kCReadTag, tag);
        if (LI->getType()->isIntegerTy() && bitFieldStorageRead(LI))
          LI->setMetadata(kBitFieldTag, tag);
      }
  }
  // Scalar locals into SSA form; debug locations are kept by both passes.
  std::vector<std::string> passes{"mem2reg", "sroa"};
  {
    PassBuilder PB;
    LoopAnalysisManager LAM;
    FunctionAnalysisManager FAM;
    CGSCCAnalysisManager CGAM;
    ModuleAnalysisManager MAM;
    PB.registerModuleAnalyses(MAM);
    PB.registerCGSCCAnalyses(CGAM);
    PB.registerFunctionAnalyses(FAM);
    PB.registerLoopAnalyses(LAM);
    PB.crossRegisterProxies(LAM, FAM, CGAM, MAM);
    FunctionPassManager FPM;
    FPM.addPass(PromotePass());
    FPM.addPass(SROAPass(SROAOptions::PreserveCFG));
    ModulePassManager MPM;
    MPM.addPass(createModuleToFunctionPassAdaptor(std::move(FPM)));
    MPM.run(*M, MAM);
  }
  if (verifyModule(*M, &errs())) {
    errs() << "module is broken after the passes\n";
    return 1;
  }

  if (listSymbols) {
    std::string out;
    writeModuleSymbols(*M, modName, printModel, out);
    return writeOut(outPath, out);
  }

  Engine E(*M, modName, std::move(apis), B);
  E.bufferTransforms = std::move(transforms);
  E.recordedCalls = std::move(recordedCalls);
  E.msgSize = std::move(msgSize);
  E.indirectRule = indirectRule;
  E.memberUnsummarised = memberUnsummarised;
  if (!buildSymbols.empty()) {
    std::string err;
    if (!E.loadBuildSymbols(buildSymbols, err)) {
      errs() << err << "\n";
      return 1;
    }
  } else {
    E.closedWorld.why = "no build symbol list given";
  }
  E.prepare();

  std::string functions, calls, apiCalls, flows, globals, params;
  E.emitFunctions(functions);
  E.counting = true;
  E.emitCalls(calls);
  E.emitApiCalls(apiCalls);
  E.emitParamFlows(flows);
  E.counting = false;
  // Globals named by the values above are known now.
  E.counting = true;
  std::map<std::string, uint64_t> hits = E.cutCount;
  E.emitGlobals(globals);
  E.cutCount = hits; // marks inside initializers are not analysis results
  E.counting = false;
  std::string stores;
  E.emitStores(stores);
  E.emitParams(params, passes);

  std::string out = "{\n\"module\":";
  jsonStr(out, modName);
  out += ",\n\"tool\":{\"name\":\"resdep-extract\",\"version\":";
  jsonStr(out, kVersion);
  out += ",\"llvm\":";
  jsonStr(out, RESDEP_LLVM_VERSION);
  out += ",\"input_sha256\":";
  jsonStr(out, sha);
  out += "},\n" + params + ",\n" + functions + ",\n" + calls + ",\n" + apiCalls + ",\n" + globals +
         ",\n" + flows + ",\n" + stores + "\n}\n";

  return writeOut(outPath, out);
}
