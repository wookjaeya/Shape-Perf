; (z) a module of the build for z_load_base.c written as IR: it reads the pointer a member holds as an
; element of a vector (VecPeek) or of a structure (AggPeek) and writes through it, or keeps the structure
; value whole (AggKeep). The C build does not produce such reads; the summary follows them the same way
; (design.md 5).

@Kept = dso_local global { ptr } zeroinitializer, align 8

define dso_local void @VecPeek(ptr noundef %P) {
entry:
  %v = load <1 x ptr>, ptr %P, align 8
  %c = extractelement <1 x ptr> %v, i64 0
  store i32 9, ptr %c, align 4
  ret void
}

define dso_local void @AggPeek(ptr noundef %P) {
entry:
  %v = load { ptr }, ptr %P, align 8
  %c = extractvalue { ptr } %v, 0
  store i32 9, ptr %c, align 4
  ret void
}

define dso_local void @AggKeep(ptr noundef %P) {
entry:
  %v = load { ptr }, ptr %P, align 8
  store { ptr } %v, ptr @Kept, align 8
  ret void
}
