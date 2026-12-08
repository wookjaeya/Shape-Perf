// JSON rendering of abstract values, locations and sources.
#include "engine.h"

#include "llvm/IR/GlobalVariable.h"

using namespace llvm;

namespace resdep {

const std::string Engine::kMaxDepth = "max_depth";
const std::string Engine::kGuardDepth = "guard_depth";
const std::string Engine::kMaxAlts = "max_alts";
const std::string Engine::kMaxNodes = "max_nodes";

// Length of a well-formed UTF-8 sequence starting at s[i], or 0.
static unsigned utf8Len(StringRef s, size_t i) {
  unsigned char c = s[i];
  unsigned n = 0;
  if (c < 0x80)
    return 1;
  if (c >= 0xC2 && c <= 0xDF)
    n = 2;
  else if (c >= 0xE0 && c <= 0xEF)
    n = 3;
  else if (c >= 0xF0 && c <= 0xF4)
    n = 4;
  else
    return 0;
  if (i + n > s.size())
    return 0;
  for (unsigned j = 1; j < n; ++j)
    if ((static_cast<unsigned char>(s[i + j]) & 0xC0) != 0x80)
      return 0;
  return n;
}

void jsonStr(std::string &o, StringRef s) {
  static const char *hex = "0123456789abcdef";
  o.push_back('"');
  for (size_t i = 0; i < s.size();) {
    unsigned char c = s[i];
    if (c == '"' || c == '\\') {
      o.push_back('\\');
      o.push_back(c);
      ++i;
    } else if (c == '\n') {
      o += "\\n";
      ++i;
    } else if (c == '\t') {
      o += "\\t";
      ++i;
    } else if (c == '\r') {
      o += "\\r";
      ++i;
    } else if (c < 0x20 || c == 0x7f) {
      o += "\\u00";
      o.push_back(hex[c >> 4]);
      o.push_back(hex[c & 15]);
      ++i;
    } else if (c < 0x80) {
      o.push_back(c);
      ++i;
    } else if (unsigned n = utf8Len(s, i)) {
      o.append(s.data() + i, n);
      i += n;
    } else {
      // A byte that is not UTF-8: written as the code point of the same number.
      o += "\\u00";
      o.push_back(hex[c >> 4]);
      o.push_back(hex[c & 15]);
      ++i;
    }
  }
  o.push_back('"');
}

std::string cleanFile(StringRef f) {
  while (f.starts_with("./"))
    f = f.drop_front(2);
  return f.str();
}

void Engine::putSite(std::string &o, const Site &s) const {
  o += "{\"file\":";
  jsonStr(o, s.file);
  o += ",\"line\":" + std::to_string(s.line) + ",\"col\":" + std::to_string(s.col) + "}";
}

static void putPath(std::string &o, const std::vector<Step> &p, bool vars) {
  o.push_back('[');
  bool first = true;
  for (const Step &s : p) {
    if (!first)
      o.push_back(',');
    first = false;
    switch (s.kind) {
    case Step::Field:
      o += "{\"field\":" + std::to_string(s.n) + "}";
      break;
    case Step::Index:
      o += "{\"index\":" + std::to_string(s.n) + "}";
      break;
    case Step::Any:
      o += "{\"index\":\"*\"";
      if (vars && !s.vid.empty()) {
        o += ",\"var\":";
        jsonStr(o, s.vid);
        if (s.count)
          o += ",\"n\":" + std::to_string(s.count);
      }
      o += "}";
      break;
    case Step::Offset:
      o += "{\"offset\":" + std::to_string(s.n) + "}";
      break;
    }
  }
  o.push_back(']');
}

void Engine::putLoc(std::string &o, const AV &a) {
  const Addr &A = *a.addr;
  o += "{\"base\":";
  switch (A.base->kind) {
  case PBase::Global:
    jsonStr(o, "@" + A.base->gv->getName().str());
    if (counting)
      globalsSeen.insert(A.base->gv);
    break;
  case PBase::Local:
    jsonStr(o, A.base->text);
    break;
  default:
    if (a.baseAV)
      putAV(o, *a.baseAV);
    else
      o += "{\"k\":\"unknown\",\"why\":\"base not rendered\"}";
    break;
  }
  o += ",\"path\":";
  putPath(o, canonPath(A.path), renderVars);
  o.push_back('}');
}

void Engine::putSrc(std::string &o, const Src &s) {
  o.push_back('{');
  switch (s.kind) {
  case Src::Init:
    o += "\"init\":";
    putAV(o, *s.value);
    break;
  case Src::Store:
    o += "\"store\":";
    putAV(o, *s.value);
    break;
  case Src::ApiOut:
    o += "\"api_out\":";
    jsonStr(o, s.text);
    o += ",\"arg\":" + std::to_string(s.arg);
    if (!s.keyAt.empty()) {
      o += ",\"key_at\":[";
      for (size_t i = 0; i < s.keyAt.size(); ++i) {
        if (i)
          o.push_back(',');
        o += "{\"index\":" + std::to_string(s.keyAt[i].first) + ",\"value\":";
        putAV(o, *s.keyAt[i].second);
        o += "}";
      }
      o += "]";
      if (counting)
        ++apiOutKeyAt;
    }
    break;
  case Src::Fmt:
    o += "\"fmt\":";
    if (s.hasFmt)
      jsonStr(o, s.text);
    else
      o += "null";
    o += ",\"args\":[";
    for (size_t i = 0; i < s.args.size(); ++i) {
      if (i)
        o.push_back(',');
      putAV(o, *s.args[i]);
    }
    o.push_back(']');
    break;
  case Src::BoundedString: {
    constexpr const char *fields[] = {"bounded_string", "default", "source_size", "dest_size"};
    for (unsigned i = 0; i < 4; ++i) {
      if (i)
        o.push_back(',');
      jsonStr(o, fields[i]);
      o.push_back(':');
      putAV(o, *s.args[i]);
    }
    break;
  }
  case Src::CopyFrom:
    o += "\"copy_from\":";
    putAV(o, *s.value);
    if (counting && s.offsetLost)
      ++copyOffsetLost;
    if (counting && s.rowsPinned)
      ++copyRowsPinned;
    break;
  case Src::PassedTo:
    o += "\"passed_to\":";
    jsonStr(o, s.text);
    o += ",\"arg\":" + std::to_string(s.arg);
    break;
  }
  if (s.hasSite) {
    o += ",\"site\":";
    putSite(o, s.site);
  }
  if (!s.fn.empty()) {
    o += ",\"fn\":";
    jsonStr(o, s.fn);
  }
  if (s.scope) {
    o += ",\"scope\":";
    jsonStr(o, s.scope);
  }
  if (s.cellMay) {
    // written through a pointer read from a cell that may be another one (design.md 3.3)
    o += ",\"cell\":\"may\"";
    if (counting)
      ++derefCellsGeneralised;
  }
  bool hasDst = renderVars && !s.dst.empty();
  if (hasDst) {
    o += ",\"dst\":";
    putPath(o, s.dst, true);
    o += ",\"in\":";
    jsonStr(o, s.inFn);
  }
  if (collectStores && s.kind == Src::Store && s.inst) {
    // a store under a guard operand: its own guards are listed in the section "stores"
    auto it = storeIds.find(s.inst);
    if (it == storeIds.end()) {
      it = storeIds.emplace(s.inst, (unsigned)storeList.size()).first;
      storeList.push_back(s.inst);
    }
    o += ",\"sid\":" + std::to_string(it->second);
    if (!hasDst) {
      o += ",\"in\":";
      jsonStr(o, s.inst->getFunction()->getName());
    }
  }
  o.push_back('}');
}

void Engine::putAV(std::string &o, const AV &a) {
  if (!a.cut.empty()) {
    if (counting)
      ++cutCount[a.cut];
    else if (cutSink)
      ++(*cutSink)[a.cut];
  }
  switch (a.k) {
  case AV::Int: {
    o += "{\"k\":\"int\",\"v\":" + std::to_string(a.v) + ",\"bits\":" + std::to_string(a.bits);
    if (a.bits > 1 && a.bits <= 64 && ((a.v >> (a.bits - 1)) & 1)) {
      // Same bits read as a signed number.
      int64_t sv = a.bits == 64 ? static_cast<int64_t>(a.v)
                                : static_cast<int64_t>(a.v) - (static_cast<int64_t>(1) << a.bits);
      o += ",\"s\":" + std::to_string(sv);
    }
    o.push_back('}');
    return;
  }
  case AV::Str:
    o += "{\"k\":\"str\",\"v\":";
    jsonStr(o, a.s);
    if (a.n)
      o += ",\"len\":" + std::to_string(a.n);
    o.push_back('}');
    return;
  case AV::Fn:
    o += "{\"k\":\"fn\",\"v\":";
    jsonStr(o, a.s);
    o.push_back('}');
    return;
  case AV::AddrK:
  case AV::Load:
    o += a.k == AV::AddrK ? "{\"k\":\"addr\",\"loc\":" : "{\"k\":\"load\",\"loc\":";
    putLoc(o, a);
    if (a.k == AV::Load || a.hasFrom) {
      o += ",\"from\":[";
      for (size_t i = 0; i < a.from.size(); ++i) {
        if (i)
          o.push_back(',');
        putSrc(o, a.from[i]);
      }
      o.push_back(']');
    }
    if (a.k == AV::Load && a.bits)
      o += ",\"bits\":" + std::to_string(a.bits);
    break;
  case AV::Param:
    o += "{\"k\":\"param\",\"func\":";
    jsonStr(o, a.s);
    o += ",\"index\":" + std::to_string(a.index);
    break;
  case AV::Ret:
    o += "{\"k\":\"ret\",\"callee\":";
    jsonStr(o, a.s);
    if (a.hasSite) {
      o += ",\"site\":";
      putSite(o, a.site);
    }
    if (!a.apiCall.empty()) {
      o += ",\"api_call\":";
      jsonStr(o, a.apiCall);
    }
    break;
  case AV::Binop:
    o += "{\"k\":\"binop\",\"op\":";
    jsonStr(o, a.s);
    o += ",\"lhs\":";
    putAV(o, *a.kids[0]);
    o += ",\"rhs\":";
    putAV(o, *a.kids[1]);
    if (a.isUnsigned)
      o += ",\"unsigned\":true";
    if (a.bits)
      o += ",\"bits\":" + std::to_string(a.bits);
    break;
  case AV::Phi:
    o += "{\"k\":\"phi\",\"alts\":[";
    for (size_t i = 0; i < a.kids.size(); ++i) {
      if (i)
        o.push_back(',');
      putAV(o, *a.kids[i]);
    }
    o.push_back(']');
    break;
  case AV::Unknown:
    o += "{\"k\":\"unknown\",\"why\":";
    jsonStr(o, a.s);
    break;
  case AV::Struct:
    o += "{\"k\":\"struct\",\"fields\":[";
    for (size_t i = 0; i < a.kids.size(); ++i) {
      if (i)
        o.push_back(',');
      putAV(o, *a.kids[i]);
    }
    o.push_back(']');
    if (!a.names.empty()) {
      o += ",\"names\":[";
      for (size_t i = 0; i < a.names.size(); ++i) {
        if (i)
          o.push_back(',');
        jsonStr(o, a.names[i]);
      }
      o.push_back(']');
    }
    break;
  case AV::Array:
    o += "{\"k\":\"array\",\"len\":" + std::to_string(a.n) + ",\"elems\":[";
    for (size_t i = 0; i < a.kids.size(); ++i) {
      if (i)
        o.push_back(',');
      putAV(o, *a.kids[i]);
    }
    o.push_back(']');
    break;
  case AV::Zeros:
    o += "{\"k\":\"zeros\",\"n\":" + std::to_string(a.n) + ",\"bytes\":" + std::to_string(a.bytes);
    break;
  }
  if (a.trunc)
    o += ",\"trunc\":" + std::to_string(a.trunc);
  if (!a.cut.empty()) {
    o += ",\"cut\":";
    jsonStr(o, a.cut);
  }
  o.push_back('}');
}

const std::string &Engine::avKey(const AVp &a) const {
  if (a->keyCache.empty()) {
    Engine *self = const_cast<Engine *>(this);
    bool saved = self->counting, savedV = self->renderVars;
    auto *savedSink = self->cutSink;
    self->counting = false;
    self->cutSink = nullptr;
    self->renderVars = true;
    std::string k;
    self->putAV(k, *a);
    self->counting = saved;
    self->cutSink = savedSink;
    self->renderVars = savedV;
    a->keyCache = std::move(k);
  }
  return a->keyCache;
}

// The identity of a value without its index variables: two values that differ
// only in them are one alternative.
const std::string &Engine::avKey0(const AVp &a) const {
  if (a->keyCache0.empty()) {
    Engine *self = const_cast<Engine *>(this);
    bool saved = self->counting, savedV = self->renderVars;
    auto *savedSink = self->cutSink;
    self->counting = false;
    self->cutSink = nullptr;
    self->renderVars = false;
    std::string k;
    self->putAV(k, *a);
    self->counting = saved;
    self->cutSink = savedSink;
    self->renderVars = savedV;
    a->keyCache0 = std::move(k);
  }
  return a->keyCache0;
}

} // namespace resdep
