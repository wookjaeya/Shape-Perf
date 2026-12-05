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
 * read (33), the integer is formatted by %s (34). */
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
App_t               AppData;
extern uintptr      Stash; /* defined by another module of the build */
void               *memcpy(void *dst, const void *src, unsigned long n);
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
#endif
    W = AppData.Tbl;
    for (i = 0; i < 2; ++i)
    {
        Dispatch(W);
        ++W;
    }
}
