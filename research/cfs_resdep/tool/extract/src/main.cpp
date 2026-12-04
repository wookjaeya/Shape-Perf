// resdep-extract: reads one module's bitcode and writes facts/<module>.json
// (docs/design.md sections 3.2-3.5).
#include "engine.h"

#include "llvm/ADT/StringExtras.h"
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
            " [--zero-run N] [--indirect-target-rule exact|module]\n";
  return 2;
}

static bool loadApis(const std::string &path, std::map<std::string, ApiSpec> &apis,
                     BufferTransforms &transforms) {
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
        s.args.push_back(arg);
      }
    }
    std::sort(s.args.begin(), s.args.end(),
              [](const ApiArg &x, const ApiArg &y) { return x.index < y.index; });
    apis[kv.first.str()] = std::move(s);
  }
  return true;
}

int main(int argc, char **argv) {
  std::string modName, apisPath, inPath, outPath;
  std::string indirectRule = "exact";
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
    else
      return usage(argv[0]);
  }
  if (modName.empty() || apisPath.empty() || inPath.empty() || outPath.empty())
    return usage(argv[0]);
  if (B.maxDepth < 1 || B.guardDepth < 0 || B.maxAlts < 1 || B.maxNodes < 1 || B.zeroRun < 1) {
    errs() << "bounds must be positive\n";
    return 2;
  }
  if (indirectRule != "exact" && indirectRule != "module") {
    errs() << "--indirect-target-rule must be exact or module\n";
    return 2;
  }

  std::map<std::string, ApiSpec> apis;
  BufferTransforms transforms;
  if (!loadApis(apisPath, apis, transforms))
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

  Engine E(*M, modName, std::move(apis), B);
  E.bufferTransforms = std::move(transforms);
  E.indirectRule = indirectRule;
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
