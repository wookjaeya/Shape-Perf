// Rendering of global initializers as nested value trees.
#include "engine.h"

#include "llvm/BinaryFormat/Dwarf.h"
#include "llvm/IR/Constants.h"
#include "llvm/IR/DebugInfoMetadata.h"

using namespace llvm;

namespace resdep {

namespace {

bool isZeroAV(const AV &a) {
  switch (a.k) {
  case AV::Int:
    return a.v == 0;
  case AV::Str:
    return a.s.empty();
  case AV::Zeros:
    return true;
  case AV::Struct:
  case AV::Array:
    for (const AVp &k : a.kids)
      if (!isZeroAV(*k))
        return false;
    return true;
  default:
    return false;
  }
}

AVp zerosAV(uint64_t n, uint64_t bytes) {
  auto z = std::make_shared<AV>();
  z->k = AV::Zeros;
  z->n = n;
  z->bytes = bytes;
  return z;
}

// Array node; runs of at least `zeroRun` zero elements become one "zeros" node.
AVp arrayAV(const std::vector<AVp> &elems, uint64_t elemBytes, int zeroRun) {
  auto n = std::make_shared<AV>();
  n->k = AV::Array;
  n->n = elems.size();
  size_t i = 0;
  while (i < elems.size()) {
    size_t j = i;
    while (j < elems.size() && isZeroAV(*elems[j]))
      ++j;
    if (j - i >= (size_t)zeroRun) {
      n->kids.push_back(zerosAV(j - i, (j - i) * elemBytes));
      i = j;
    } else if (j > i) {
      for (; i < j; ++i)
        n->kids.push_back(elems[i]);
    } else {
      n->kids.push_back(elems[i]);
      ++i;
    }
  }
  return n;
}

// A char array: text up to the first NUL when the rest is padding, else numbers.
AVp bytesAV(const Engine &E, const std::vector<uint8_t> &b) {
  size_t z = 0;
  while (z < b.size() && b[z] != 0)
    ++z;
  bool text = true;
  for (size_t i = 0; i < z; ++i)
    if (!((b[i] >= 0x20 && b[i] < 0x7f) || b[i] == '\t' || b[i] == '\n' || b[i] == '\r'))
      text = false;
  for (size_t i = z; i < b.size(); ++i)
    if (b[i] != 0)
      text = false;
  if (text) {
    auto s = std::make_shared<AV>();
    s->k = AV::Str;
    s->s.assign(b.begin(), b.begin() + z);
    s->n = b.size();
    return s;
  }
  std::vector<AVp> elems;
  for (uint8_t c : b)
    elems.push_back(E.intAV(c, 8));
  return arrayAV(elems, 1, E.B.zeroRun);
}

// clang writes an array whose elements differ in type, or whose tail is all
// zero, as an unnamed packed struct of elements and sub-arrays of one type.
Type *flattenedElemType(const StructType *ST) {
  if (!ST->isLiteral() || !ST->isPacked() || ST->getNumElements() == 0)
    return nullptr;
  auto fits = [&](Type *T) {
    for (Type *m : ST->elements()) {
      if (m == T)
        continue;
      auto *AT = dyn_cast<ArrayType>(m);
      if (!AT || AT->getElementType() != T)
        return false;
    }
    return true;
  };
  Type *first = ST->getElementType(0);
  if (fits(first))
    return first;
  if (auto *AT = dyn_cast<ArrayType>(first))
    if (fits(AT->getElementType()))
      return AT->getElementType();
  return nullptr;
}

} // namespace

AVp Engine::renderConst(const Constant *C) {
  Type *Ty = C->getType();
  if (auto *CI = dyn_cast<ConstantInt>(C))
    return intAV(CI->getValue());
  if (isa<ConstantFP>(C))
    return unknownAV("float constant");
  if (Ty->isPointerTy())
    return constAV(C, 0);
  if (isa<UndefValue>(C))
    return unknownAV("undef");
  if (auto *AT = dyn_cast<ArrayType>(Ty)) {
    uint64_t N = AT->getNumElements();
    Type *ET = AT->getElementType();
    uint64_t es = DL.getTypeAllocSize(ET);
    if (ET->isIntegerTy(8)) {
      std::vector<uint8_t> b(N, 0);
      if (!C->isNullValue())
        for (uint64_t i = 0; i < N; ++i)
          if (auto *E = dyn_cast_or_null<ConstantInt>(C->getAggregateElement(i)))
            b[i] = E->getZExtValue();
      return bytesAV(*this, b);
    }
    if (C->isNullValue()) {
      auto n = std::make_shared<AV>();
      n->k = AV::Array;
      n->n = N;
      if (N)
        n->kids.push_back(zerosAV(N, N * es));
      return n;
    }
    std::vector<AVp> elems;
    std::map<const Constant *, AVp> cache;
    for (uint64_t i = 0; i < N; ++i) {
      const Constant *E = C->getAggregateElement(i);
      if (!E) {
        elems.push_back(unknownAV("element not readable"));
        continue;
      }
      AVp &r = cache[E];
      if (!r)
        r = renderConst(E);
      elems.push_back(r);
    }
    return arrayAV(elems, es, B.zeroRun);
  }
  if (auto *ST = dyn_cast<StructType>(Ty)) {
    if (Type *T = flattenedElemType(ST)) {
      uint64_t es = DL.getTypeAllocSize(T);
      std::vector<const Constant *> flat;
      for (unsigned i = 0; i < ST->getNumElements(); ++i) {
        const Constant *m = C->getAggregateElement(i);
        if (!m)
          return unknownAV("element not readable");
        if (m->getType() == T) {
          flat.push_back(m);
        } else {
          uint64_t k = cast<ArrayType>(m->getType())->getNumElements();
          for (uint64_t j = 0; j < k; ++j)
            flat.push_back(m->getAggregateElement(j));
        }
      }
      if (T->isIntegerTy(8)) {
        std::vector<uint8_t> b;
        for (const Constant *E : flat) {
          auto *CI = dyn_cast_or_null<ConstantInt>(E);
          b.push_back(CI ? CI->getZExtValue() : 0);
        }
        return bytesAV(*this, b);
      }
      std::vector<AVp> elems;
      std::map<const Constant *, AVp> cache;
      for (const Constant *E : flat) {
        if (!E) {
          elems.push_back(unknownAV("element not readable"));
          continue;
        }
        AVp &r = cache[E];
        if (!r)
          r = renderConst(E);
        elems.push_back(r);
      }
      return arrayAV(elems, es, B.zeroRun);
    }
    if (C->isNullValue())
      return zerosAV(1, DL.getTypeAllocSize(Ty));
    auto n = std::make_shared<AV>();
    n->k = AV::Struct;
    for (unsigned i = 0; i < ST->getNumElements(); ++i) {
      const Constant *m = C->getAggregateElement(i);
      n->kids.push_back(m ? renderConst(m) : unknownAV("element not readable"));
    }
    return n;
  }
  if (auto *CE = dyn_cast<ConstantExpr>(C))
    return eval(CE, nullptr, 0);
  return unknownAV("constant of an unsupported type");
}

AVp Engine::renderGlobalInit(const GlobalVariable *GV) {
  return renderConst(GV->getInitializer());
}

AVp Engine::renderTableImage(const GlobalVariable *GV) {
  const Constant *init = GV->getInitializer();
  auto *layoutType = dyn_cast<StructType>(init->getType());
  if (!layoutType || !layoutType->isLiteral() || init->isNullValue())
    return renderConst(init);

  SmallVector<DIGlobalVariableExpression *, 1> debug;
  GV->getDebugInfo(debug);
  const DIType *decl = debug.size() == 1 ? debug.front()->getVariable()->getType() : nullptr;
  while (const auto *derived = dyn_cast_or_null<DIDerivedType>(decl)) {
    if (derived->getTag() != dwarf::DW_TAG_typedef && derived->getTag() != dwarf::DW_TAG_const_type)
      break;
    decl = derived->getBaseType();
  }
  const auto *record = dyn_cast_or_null<DICompositeType>(decl);
  if (!record || record->getTag() != dwarf::DW_TAG_structure_type ||
      record->getSizeInBits() != DL.getTypeAllocSizeInBits(layoutType))
    return renderConst(init);

  // Clang can materialize padding in an anonymous IR structure when a
  // partially initialized array changes the enclosing initializer's type.
  // Keep a source field only when both offset and stored width agree.
  const auto *layout = DL.getStructLayout(layoutType);
  std::vector<const Constant *> fields;
  unsigned element = 0;
  for (const DINode *node : record->getElements()) {
    const auto *member = dyn_cast<DIDerivedType>(node);
    if (!member || member->getTag() != dwarf::DW_TAG_member || member->isBitField())
      return renderConst(init);
    while (element < layoutType->getNumElements() &&
           layout->getElementOffsetInBits(element) < member->getOffsetInBits()) {
      if (!isa_and_nonnull<UndefValue>(init->getAggregateElement(element++)))
        return renderConst(init);
    }
    if (element == layoutType->getNumElements() ||
        layout->getElementOffsetInBits(element) != member->getOffsetInBits() ||
        DL.getTypeStoreSizeInBits(layoutType->getElementType(element)) != member->getSizeInBits())
      return renderConst(init);
    const Constant *field = init->getAggregateElement(element++);
    if (!field)
      return renderConst(init);
    fields.push_back(field);
  }
  if (fields.empty() || fields.size() == layoutType->getNumElements())
    return renderConst(init);
  for (; element < layoutType->getNumElements(); ++element)
    if (!isa_and_nonnull<UndefValue>(init->getAggregateElement(element)))
      return renderConst(init);

  auto result = std::make_shared<AV>();
  result->k = AV::Struct;
  for (const Constant *field : fields)
    result->kids.push_back(renderConst(field));
  return result;
}

} // namespace resdep
