/* (zc) module one of a build with zc_callee.c and zc_strong.c; VARIANT picks what it does between copying the
 * rows of the table of handlers from a constant table and calling through them. The call through the table is
 * bound and each handler pinned to its own row only when the handlers' addresses are shown not to leave the
 * module (design.md 3.12, member extent in 5).
 * Nested callees (not applied, not bound): the callee hands the pointer read from Self (1) or the address it
 * received (2) to a helper whose definition is weak (the linker takes another module's), or to a helper that
 * another module of the build also defines (3). Control: a static helper of the callee's module that does
 * nothing (4: applied, bound, pinned).
 * A row passed down a chain of functions longer than the value depth (5): the last one reads a byte of the
 * handler into Stash, which another module defines; the read is not placed (not bound).
 * Printing: the callee prints the address it received as an integer after a structure passed in memory (6:
 * not applied, not bound); control: after a structure passed in two registers (7: applied, bound).
 * Values read from the member and kept (G4): an integer as wide as a pointer (8: the summary is not complete;
 * not applied, not bound), a narrower integer (9: applied, bound), a narrower integer of a union whose other
 * member holds the address of Count (10: not applied, not bound).
 * Writes the analysis does not place (G4): bytes of row 1's handler written at an index it does not place (12:
 * constant bytes, 13: row 0's handler copied byte by byte): not bound. Control: the same write into another
 * object (14: bound). A store through a pointer made from an integer while the address of a row is kept in a
 * static pointer (15: not bound); the same store with no address of AppData kept (16: bound).
 * A callee with no code in the build whose extent the model gives by a size argument (CFE_MSG_Init, extent_arg 2
 * in apis_fixture.json), given Bytes: a size within Bytes (17: applied, bound), a size larger than Bytes (18: not
 * applied, not bound), a size not known at the call (19: applied, counted).
 * C's type rule for reads not placed (G1): a read through a pointer kept in AppData whose value the analysis does
 * not place (Cursor), kept in Stash. A 16-bit read does not read the bytes of the handlers, which are declared as pointers (20: bound; the
 * read is recorded), nor those of Self holding the address of Count (22: bound); an 8-bit read may (21: not
 * bound); so may a 16-bit read when the address of Count is held in Bytes, which is not declared as a pointer
 * (23: not bound).
 * A message copied by as many bytes as its header gives (G2, CFE_SB_TransmitMsg of zc_sb.c, copies_by_size in
 * apis_fixture.json), the member Tlm: its size set by CFE_MSG_Init with sizeof(Tlm) and written by nothing else
 * (24: applied with the message size, bound). Not shown, not applied, not bound: a raw store into the size field
 * (25), a size larger than Tlm (26: the copy reaches outside it), another module's function writes the message
 * (27), no size set (28). A callee whose stack object keeping the message address has its own address kept in
 * it (29: the address is handed on).
 * The callee formats the address of Count as an integer into a buffer (G3): a stack object of its own that is only
 * printed with %s and read by strlen (30: applied, bound, the conversion recorded). Not applied, not bound: the
 * text is copied out (31), the buffer is the caller's (32: a stack object of another function), the text is
 * read (33), the integer is formatted by %s (34).
 * Stage 2c repairs. Byte copies carry addresses whatever their width (G1, design.md 5): a read not placed that
 * is a memcpy into an integer (35), a structure copy (36) or a structure of characters passed in a register to
 * another module (37) may read the handlers (not bound). A callee that copies the two 32-bit halves of Self with
 * memcpy (38) or as a structure (39) moves its bytes (not applied, not bound). A callee that keeps the address
 * in a stack object that is a union whose halves a helper hands on (40: not applied, not bound).
 * Writes the analysis does not place (G4): through a parameter of a helper at an index not placed (41), at a
 * constant place through a chain longer than the depth bound (42), at a byte index over the whole object (43),
 * by another module's function given a pointer made from an integer while a row's address is kept (44): not
 * bound. Control: the same call with no address of AppData kept (45: bound).
 * The model's size argument (G5): a size above every member read as an unsigned value (46) and a size larger
 * than what Bytes has from an address at a variable index (47): not applied, not bound.
 * A row passed to a helper of the module whose definition is weak (48) or that zc_strong.c also defines (49):
 * the address escapes (not bound); control: a static helper (50: bound). A row passed down a chain of external
 * functions longer than the depth bound to a function with no code in the build (51): the pointer it gets is
 * not placed (the cut parameter stands for the module's own callers; not bound).
 * The message size (G2) is not shown: an address into Tlm kept in a static (53), a second CFE_MSG_Init at
 * another place of Tlm (54), a size below the header's (55); the initial size field of AppData is 256 + 7, which
 * makes the copy reach outside Tlm (56). The callee's stack object leaves its sight: it stores the object's
 * address itself (57), or gives the object to a helper that copies its bytes out (58). None is bound.
 * Stage 2c, second repair. Writes through a pointer read from memory (G4, design.md 3.12): Pass 4 indexes them
 * under the cell the pointer was read from, so they may hit any object whose address is kept in memory. With
 * the address of row 1 kept in Saved: a byte of its handler written through Saved (59), a third handler stored
 * through Saved (60): not bound. Control: a write through a pointer kept to another object while no address of
 * AppData is kept (61: bound). Byte steps found through the module's calls: a step over the whole AppData
 * returned by a function of the module (62), made by the caller of a helper that writes through its parameter
 * (63): not bound. Reads by a byte step over the whole AppData (the escape judgment, design.md 3.12): 8-bit
 * reads kept in another module's memory (64) and a pointer read that way (65) may read the handlers: not bound.
 * Controls: a byte at a constant place (66: bound), a 16-bit read (67: bound, the read relies on C's type rule).
 * A pointer-wide integer read from Self (the address of Count) read back as another type through a union (G4):
 * a double (68), a vector of its halves (69), its bytes (70): not applied, not bound. C's conversions: halves
 * made by a shift and truncations (71: applied, bound), a conversion to a double (72: not applied, not bound).
 * A byte pointer a loop advances over the whole AppData: writing (73: not bound), reading into another module's
 * memory (74: the handlers' addresses escape, not bound). A write of known size past the member it starts in
 * (75: memset of 64 bytes from Count over the table: not bound); control: a copy of the whole table through its
 * first row (76: bound). A 32-byte read from Self, past it over row 0's handler, into another module's memory
 * (77: not bound). A copy of a length not known into Count (78: not bound); control: the same into a member of
 * another object (79: bound).
 * Stage 2c, third repair. A constant distance in bytes from the start of AppData past its first array of bytes
 * (Pkt.Hdr) is placed at the byte it designates, not as an element of that array (design.md 3.12): a byte of row
 * 1's handler written (80: not bound) or read into another module's memory (81: not bound); a third handler
 * stored over row 1's (82: bound to the three, the third pinned to row 1). A negative constant subscript of the
 * member after the table lands in row 1's handler (83: not bound). The address of row 1 in the initializer of a
 * static pointer (clang writes it as a byte distance from AppData), its Name written through it (84: not bound;
 * the table's member is the one kept). A kept address that steps over AppData by a byte index not constant
 * (85: not bound). A constant subscript outside a one-element view of row Row's Name, after the variable row,
 * written (86: not bound, index_outside_array) and read as the target of a call (87: that call is not bound,
 * target_read_outside_array). */
#include "cfe_stub.h"
#include "zc_types.h"

static CFE_TBL_Handle_t H;
static void             HandA(Wrap_t *W)
{
    char Buf[20];
    strncpy(Buf, W->Name, sizeof(Buf));
    CFE_TBL_Share(&H, Buf);
}
static void HandB(Wrap_t *W)
{
    char Buf[20];
    strncpy(Buf, W->Name, sizeof(Buf));
    CFE_TBL_Share(&H, Buf);
}
static const Wrap_t INIT[2] = {{"OWNER.A", HandA}, {"OWNER.B", HandB}};
#if VARIANT == 56
App_t AppData = {.Tlm = {.Hdr = {0, 0, 0, 0, 1, 0}}}; /* the size field starts at 256 (size 263) */
#else
App_t AppData;
#endif
extern uintptr      Stash; /* defined by another module of the build */
void               *memcpy(void *dst, const void *src, unsigned long n);
void               *memset(void *dst, int c, unsigned long n);
typedef unsigned long V4u64_t __attribute__((vector_size(32)));
static uint32       Other;
static Wrap_t      *Saved;
int                 Row;

#if VARIANT == 5
static void L10(Wrap_t *p)
{
    Stash = *(uint8 *)&p->Fn; /* a byte of the handler (a character read: C's type rule does not apply) */
}
static void L9(Wrap_t *p) { L10(p); }
static void L8(Wrap_t *p) { L9(p); }
static void L7(Wrap_t *p) { L8(p); }
static void L6(Wrap_t *p) { L7(p); }
static void L5(Wrap_t *p) { L6(p); }
static void L4(Wrap_t *p) { L5(p); }
static void L3(Wrap_t *p) { L4(p); }
static void L2(Wrap_t *p) { L3(p); }
static void L1(Wrap_t *p) { L2(p); }
#endif

#if VARIANT == 41
static void Wb(uint8 *p)
{
    p[Row] = 7; /* a byte at an index not placed, through the parameter */
}
#endif
#if VARIANT == 42
static void S10(uint8 *p)
{
    *p = 7; /* a constant place, through a parameter cut at the depth bound */
}
static void S9(uint8 *p) { S10(p); }
static void S8(uint8 *p) { S9(p); }
static void S7(uint8 *p) { S8(p); }
static void S6(uint8 *p) { S7(p); }
static void S5(uint8 *p) { S6(p); }
static void S4(uint8 *p) { S5(p); }
static void S3(uint8 *p) { S4(p); }
static void S2(uint8 *p) { S3(p); }
static void S1(uint8 *p) { S2(p); }
#endif
#if VARIANT == 48
__attribute__((weak)) void WeakTouch(Wrap_t *W)
{
    (void)W;
}
#endif
#if VARIANT == 49
void DupTouch(Wrap_t *W) /* zc_strong.c defines it too */
{
    (void)W;
}
#endif
#if VARIANT == 50
static void NoopTouch(Wrap_t *W)
{
    (void)W;
}
#endif
#if VARIANT == 51
void E10(Wrap_t *p) { CFE_MSG_Init(p, CFE_SB_ValueToMsgId(1), 8); } /* a model API with no code in the build */
void E9(Wrap_t *p) { E10(p); }
void E8(Wrap_t *p) { E9(p); }
void E7(Wrap_t *p) { E8(p); }
void E6(Wrap_t *p) { E7(p); }
void E5(Wrap_t *p) { E6(p); }
void E4(Wrap_t *p) { E5(p); }
void E3(Wrap_t *p) { E4(p); }
void E2(Wrap_t *p) { E3(p); }
void E1(Wrap_t *p) { E2(p); }
#endif
#if VARIANT == 53
static uint8 *SavedHdr;
#endif
#if VARIANT == 60 || VARIANT == 82
static void HandC(Wrap_t *W)
{
    (void)W;
    CFE_TBL_Share(&H, "OTHER.C");
}
#endif
#if VARIANT == 61
static uint32 *SavedOther;
#endif
#if VARIANT == 84
static Wrap_t *RowInit = &AppData.Tbl[1]; /* in the initializer: a byte distance from AppData */
#endif
#if VARIANT == 85
static uint8 *SavedB;
#endif
typedef void (*Fn_t)(Wrap_t *W);
#if VARIANT == 79
static struct
{
    uint32 a;
    uint8  b[8];
} OtherS;
#endif
#if VARIANT == 62
static uint8 *At(int k)
{
    return (uint8 *)&AppData + k; /* a byte step over the whole AppData, returned */
}
#endif
#if VARIANT == 63
static void Put(uint8 *p)
{
    *p = 0xFF; /* through the parameter: the caller made the step */
}
#endif

void Dispatch(Wrap_t *W)
{
    if (W->Fn)
        W->Fn(W);
}
void Setup(void)
{
    Wrap_t *W = AppData.Tbl;
    int     i;
    for (i = 0; i < 2; ++i)
    {
        *W = INIT[i];
        ++W;
    }
#if VARIANT == 1
    AppData.Self = &AppData.Count;
    PeekW(&AppData.Self);
#elif VARIANT == 2
    TouchW(&AppData.Count);
#elif VARIANT == 3
    TouchS(&AppData.Count);
#elif VARIANT == 4
    TouchN(&AppData.Count);
#elif VARIANT == 5
    L1(&AppData.Tbl[0]);
#elif VARIANT == 6
    ShowByval(&AppData.Count);
#elif VARIANT == 7
    ShowPair(&AppData.Count);
#elif VARIANT == 8
    KeepWide(&AppData.Wide);
#elif VARIANT == 9
    KeepHalf(&AppData.Half);
#elif VARIANT == 10
    AppData.U.P = &AppData.Count;
    KeepUnionWord(AppData.U.W);
#elif VARIANT == 12
    for (i = 0; i < 8; ++i)
        ((uint8 *)&AppData.Tbl[1].Fn)[i] = 7;
#elif VARIANT == 13
    for (i = 0; i < 8; ++i)
        ((uint8 *)&AppData.Tbl[1].Fn)[i] = ((uint8 *)&AppData.Tbl[0].Fn)[i];
#elif VARIANT == 14
    for (i = 0; i < 4; ++i)
        ((uint8 *)&Other)[i] = 7;
#elif VARIANT == 15
    Saved                           = &AppData.Tbl[1];
    *(uintptr *)(AppData.Wide + Row) = 0; /* a pointer made from an integer sum */
#elif VARIANT == 16
    *(uintptr *)(AppData.Wide + Row) = 0; /* a pointer made from an integer sum */
#elif VARIANT == 17
    CFE_MSG_Init(AppData.Bytes, CFE_SB_ValueToMsgId(1), sizeof(AppData.Bytes));
#elif VARIANT == 18
    CFE_MSG_Init(AppData.Bytes, CFE_SB_ValueToMsgId(1), sizeof(AppData.Bytes) + 16);
#elif VARIANT == 19
    CFE_MSG_Init(AppData.Bytes, CFE_SB_ValueToMsgId(1), (unsigned long)Row);
#elif VARIANT == 20
    AppData.Cursor = Somewhere16 + Row;
    Stash          = *AppData.Cursor;
#elif VARIANT == 21
    AppData.Cursor8 = Somewhere8 + Row;
    Stash           = *AppData.Cursor8;
#elif VARIANT == 22
    AppData.Self   = &AppData.Count;
    AppData.Cursor = Somewhere16 + Row;
    Stash          = *AppData.Cursor;
#elif VARIANT == 23
    {
        uint32 *q = &AppData.Count;
        memcpy(AppData.Bytes, &q, sizeof(q));
    }
    AppData.Cursor = Somewhere16 + Row;
    Stash          = *AppData.Cursor;
#elif VARIANT == 24
    CFE_MSG_Init(&AppData.Tlm, CFE_SB_ValueToMsgId(1), sizeof(AppData.Tlm));
    CFE_SB_TransmitMsg(&AppData.Tlm, 1);
#elif VARIANT == 25
    CFE_MSG_Init(&AppData.Tlm, CFE_SB_ValueToMsgId(1), sizeof(AppData.Tlm));
    AppData.Tlm.Hdr[5] = 0xFF;
    CFE_SB_TransmitMsg(&AppData.Tlm, 1);
#elif VARIANT == 26
    CFE_MSG_Init(&AppData.Tlm, CFE_SB_ValueToMsgId(1), sizeof(AppData.Tlm) + 8);
    CFE_SB_TransmitMsg(&AppData.Tlm, 1);
#elif VARIANT == 27
    CFE_MSG_Init(&AppData.Tlm, CFE_SB_ValueToMsgId(1), sizeof(AppData.Tlm));
    StampMsg(&AppData.Tlm);
    CFE_SB_TransmitMsg(&AppData.Tlm, 1);
#elif VARIANT == 28
    CFE_SB_TransmitMsg(&AppData.Tlm, 1);
#elif VARIANT == 29
    SendKeep(&AppData.Tlm);
#elif VARIANT == 30
    ShowAddr(&AppData.Count);
#elif VARIANT == 31
    ShowAddrKept(&AppData.Count);
#elif VARIANT == 32
    ShowAddrParam(&AppData.Count);
#elif VARIANT == 33
    ShowAddrRead(&AppData.Count);
#elif VARIANT == 34
    ShowAddrString(&AppData.Count);
#elif VARIANT == 35
    {
        uintptr w;
        AppData.Cursor8 = Somewhere8 + Row;
        memcpy(&w, AppData.Cursor8, sizeof(w)); /* a byte copy into an integer */
        Stash = w;
    }
#elif VARIANT == 36
    {
        TwoWords_t s;
        AppData.Cursor8 = Somewhere8 + Row;
        s               = *(TwoWords_t *)AppData.Cursor8; /* a structure copy */
        Stash           = s.a;
    }
#elif VARIANT == 37
    AppData.Cursor8 = Somewhere8 + Row;
    KeepChars(*(Chars8_t *)AppData.Cursor8); /* a structure of characters passed in a register */
#elif VARIANT == 38
    AppData.Self = &AppData.Count;
    CopyHalves(&AppData.Self);
#elif VARIANT == 39
    AppData.Self = &AppData.Count;
    CopyPair(&AppData.Self);
#elif VARIANT == 40
    KeepInUnion(&AppData.Count);
#elif VARIANT == 41
    Wb((uint8 *)&AppData.Tbl[1].Fn);
#elif VARIANT == 42
    S1((uint8 *)&AppData.Tbl[1].Fn);
#elif VARIANT == 43
    ((uint8 *)&AppData)[Row] = 0xFF; /* a byte anywhere in AppData */
#elif VARIANT == 44
    Saved = &AppData.Tbl[1];
    FillOut((void *)(AppData.Wide + Row)); /* a pointer made from an integer sum */
#elif VARIANT == 45
    FillOut((void *)(AppData.Wide + Row));
#elif VARIANT == 46
    CFE_MSG_Init(AppData.Bytes, CFE_SB_ValueToMsgId(1), (unsigned long)-1);
#elif VARIANT == 47
    CFE_MSG_Init(&AppData.Bytes[Row & 7], CFE_SB_ValueToMsgId(1), 6);
#elif VARIANT == 48
    WeakTouch(&AppData.Tbl[0]);
#elif VARIANT == 49
    DupTouch(&AppData.Tbl[0]);
#elif VARIANT == 50
    NoopTouch(&AppData.Tbl[0]);
#elif VARIANT == 51
    E1(&AppData.Tbl[0]);
#elif VARIANT == 53
    CFE_MSG_Init(&AppData.Tlm, CFE_SB_ValueToMsgId(1), sizeof(AppData.Tlm));
    SavedHdr = AppData.Tlm.Hdr; /* an address into Tlm kept */
    CFE_SB_TransmitMsg(&AppData.Tlm, 1);
#elif VARIANT == 54
    CFE_MSG_Init(&AppData.Tlm, CFE_SB_ValueToMsgId(1), sizeof(AppData.Tlm));
    CFE_MSG_Init(&AppData.Tlm.Hdr[2], CFE_SB_ValueToMsgId(1), 8); /* clears the size field from another place */
    CFE_SB_TransmitMsg(&AppData.Tlm, 1);
#elif VARIANT == 55
    CFE_MSG_Init(&AppData.Tlm, CFE_SB_ValueToMsgId(1), 3); /* below the header's size */
    CFE_SB_TransmitMsg(&AppData.Tlm, 1);
#elif VARIANT == 56
    CFE_MSG_Init(&AppData.Tlm, CFE_SB_ValueToMsgId(1), sizeof(AppData.Tlm));
    CFE_SB_TransmitMsg(&AppData.Tlm, 1);
#elif VARIANT == 57
    SendKeepDirect(&AppData.Tlm);
#elif VARIANT == 58
    SendCopyOut(&AppData.Tlm);
#elif VARIANT == 59
    Saved                    = &AppData.Tbl[1];
    ((uint8 *)&Saved->Fn)[0] = 7; /* through a pointer read from memory */
#elif VARIANT == 60
    Saved     = &AppData.Tbl[1];
    Saved->Fn = HandC;
#elif VARIANT == 61
    SavedOther  = &Other;
    *SavedOther = 7;
#elif VARIANT == 62
    *At(Row) = 0xFF;
#elif VARIANT == 63
    Put((uint8 *)&AppData + Row);
#elif VARIANT == 64
    for (i = 0; i < 8; ++i)
        Somewhere8[i] = ((uint8 *)&AppData)[Row + i]; /* bytes anywhere in AppData */
#elif VARIANT == 65
    *(void **)Somewhere8 = *(void **)((uint8 *)&AppData + Row); /* a pointer anywhere in AppData */
#elif VARIANT == 66
    Somewhere8[0] = ((uint8 *)&AppData)[3]; /* a byte of Pkt.Hdr */
#elif VARIANT == 67
    Stash = *(uint16 *)((uint8 *)&AppData + Row); /* a 16-bit read anywhere in AppData */
#elif VARIANT == 68
    AppData.Self = &AppData.Count;
    PunDouble(&AppData.Self);
#elif VARIANT == 69
    AppData.Self = &AppData.Count;
    PunHalves(&AppData.Self);
#elif VARIANT == 70
    AppData.Self = &AppData.Count;
    PunBytes(&AppData.Self);
#elif VARIANT == 71
    AppData.Self = &AppData.Count;
    ShiftHalves(&AppData.Self);
#elif VARIANT == 72
    AppData.Self = &AppData.Count;
    ToDouble(&AppData.Self);
#elif VARIANT == 73
    {
        uint8 *q = (uint8 *)&AppData;
        for (i = 0; i < Row; ++i)
            *q++ = 0; /* a constant step repeated by the loop */
    }
#elif VARIANT == 74
    {
        const uint8 *q = (const uint8 *)&AppData;
        for (i = 0; i < Row; ++i)
            Somewhere8[i] = *q++;
    }
#elif VARIANT == 75
    memset(&AppData.Count, 7, 64); /* from Count over Self and the table */
#elif VARIANT == 76
    memcpy(AppData.Tbl, INIT, sizeof(INIT)); /* the whole table, through its first row */
#elif VARIANT == 77
    *(V4u64_t *)Somewhere8 = *(const V4u64_t *)&AppData.Self; /* 32 bytes from Self: row 0's handler among them */
#elif VARIANT == 78
    memcpy(&AppData.Count, Somewhere8, (unsigned long)Row); /* a length not known */
#elif VARIANT == 79
    memcpy(OtherS.b, Somewhere8, (unsigned long)Row);
#elif VARIANT == 80
    ((uint8 *)&AppData)[__builtin_offsetof(App_t, Tbl[1].Fn)] = 7; /* past Pkt.Hdr: a byte of row 1's handler */
#elif VARIANT == 81
    Somewhere8[0] = ((const uint8 *)&AppData)[__builtin_offsetof(App_t, Tbl[1].Fn)];
#elif VARIANT == 82
    *(Fn_t *)((uint8 *)&AppData + __builtin_offsetof(App_t, Tbl[1].Fn)) = HandC;
#elif VARIANT == 83
    AppData.Bytes[-8] = 7; /* the byte 8 before Bytes: row 1's handler */
#elif VARIANT == 84
    RowInit->Name = "EVIL.Y";
#elif VARIANT == 85
    SavedB    = (uint8 *)&AppData + Row;
    SavedB[0] = 7;
#elif VARIANT == 86
    (*(uint8(*)[1]) & AppData.Tbl[Row].Name)[3] = 7; /* a byte of row Row's Name, outside the [1] view */
#elif VARIANT == 87
    ((Fn_t)(*(void *(*)[1]) & AppData.Tbl[Row].Name)[1])(&AppData.Tbl[0]); /* row Row's Fn, outside the view */
#endif
    W = AppData.Tbl;
    for (i = 0; i < 2; ++i)
    {
        Dispatch(W);
        ++W;
    }
}
