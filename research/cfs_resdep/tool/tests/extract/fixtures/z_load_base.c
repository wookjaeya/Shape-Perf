/* (z) the member-extent assumption and pointers read from the member (design.md 5). Module one of a build
 * with z_load_callee.c; VARIANT picks the call. Member Self of the object holds the address of member Count.
 * A callee that reads that pointer and steps from it to the table of handlers is not covered by the
 * assumption for Self: the assumption is not applied and the call through the table is not bound
 * (1: Self is passed; 2: the pointer is kept in a member of another static object, and that member is
 * passed; 4: a callee with no code in the build gets Self; 6: the callee copies Self's bytes out).
 * Controls: 3 (the callee reads the pointer and only compares it), 5 (a callee with no code in the build
 * gets Count, which holds no pointer), 7 (the callee reads the pointer and only prints it as an integer):
 * applied, bound and pinned.
 * More forms (not applied, not bound): the callee reads Self's value as an integer and keeps it (8); reads
 * the bytes of a pointer the module put into Bytes as an integer and keeps them (10); reads the handler
 * through the pointer read (11); makes the integer read a pointer again (12); passes the pointer read to a
 * function of its module that writes through it (13); returns it (15); copies Self's bytes with strncpy
 * (16); a callee with no code in the build gets Box, whose type has a pointer (17), or Bytes holding a
 * pointer into the object (18); the pointer read as an element of a vector (19) or of a structure (20), or
 * a structure value with the pointer kept whole (21) (z_load_ir.ll); Bytes gets the address of Count by a copy
 * out of a constant that holds it, and the callee keeps those bytes as an integer (22: a constant pointer, 23:
 * a row of a constant table) or has no code in the build (24: a row not known). Controls (applied, bound,
 * pinned): the callee keeps Count's value (9); passes the pointer read to a function of its module that only
 * prints it (14: the printed conversion is recorded); the row copied out of the constant table holds no
 * pointer (25); the callee reads Self's bytes as an integer and only prints it (26: Self may hold a pointer,
 * so the read is recorded as a printed conversion the call relies on); the callee reads Count's value and
 * only prints it (27: Count holds no pointer, nothing is recorded for the call). A byte-wise copy carries an
 * address too: Bytes gets the bytes of a local that keeps the address of Count (28), of a constant pointer
 * (29), or of the pointer member of a static object (31), and the callee keeps them as an integer: not
 * applied, not bound; control: the bytes copied are another member of that static object (30): applied,
 * bound. The module itself gives a byte of the local that keeps the address to another module (32): the
 * address leaves the module, not bound. A handler prints a byte read through its parameter, which the calls
 * through the table give as rows of the table: a byte of its own row (33: no kept pointer there; applied,
 * bound), or a byte 8 before the first row, which is in Self (34: not bound). The bytes of the local that keeps
 * the address are copied into Stash, which the other module defines (35: not bound).
 * The handler's own address read as bytes, an integer or a floating value carries it as well as a pointer read
 * (not bound): its bytes copied into Bytes, which the callee keeps as an integer (36: one byte at a time, 37: one
 * integer read, 38: from the constant table, 39: by memcpy into an integer local, 43: as a double), its low half
 * put into Count (40), its bytes copied into a local buffer given to another module (41), or the integer read
 * stored into Stash, which the other module defines (42: no member is passed), its low half copied byte by byte
 * into Count at an index the analysis does not place, so AppData may hold it anywhere (46). Controls (applied,
 * bound, pinned):
 * the name pointer's bytes (44) or a counter (45) copied into Bytes. */
#include "cfe_stub.h"
#include "z_load_types.h"

static CFE_TBL_Handle_t H;

static void HandA(Wrap_t *W)
{
#if VARIANT == 33
    CFE_EVS_SendEvent(1, 2, "%u", ((uint8 *)W)[0]); /* a byte of its own row */
#elif VARIANT == 34
    CFE_EVS_SendEvent(1, 2, "%u", ((uint8 *)W - 8)[0]); /* a byte 8 before the row */
#endif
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
static struct
{
    uint32  Pad;
    uint32 *P;
} Cur;

#if VARIANT >= 22
void *memcpy(void *dst, const void *src, unsigned long n);
static uint32 *const KeepQ = &AppData.Count;
static const struct
{
    uint32 *P;
} KeepT[2] = {{0}, {&AppData.Count}};
int Row;
static struct
{
    uint32 *P;
    uint8   B[8];
} Keep2 = {&AppData.Count, {0}};
#endif

void Dispatch(Wrap_t *W)
{
    if (W->Fn)
    {
        W->Fn(W);
    }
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
    Peek(&AppData.Self); /* reads Self and steps to the table */
#elif VARIANT == 2
    Cur.P = &AppData.Count;
    Peek(&Cur.P); /* the same through a member of another object */
#elif VARIANT == 3
    AppData.Self = &AppData.Count;
    Look(&AppData.Self); /* control: reads Self and only compares it */
#elif VARIANT == 4
    AppData.Self = &AppData.Count;
    Unseen(&AppData.Self); /* no code in the build; Self holds a pointer */
#elif VARIANT == 5
    UnseenCount(&AppData.Count); /* control: no code in the build; Count holds no pointer */
#elif VARIANT == 6
    AppData.Self = &AppData.Count;
    CopyOut(&AppData.Self); /* copies Self's bytes and follows the copy */
#elif VARIANT == 7
    AppData.Self = &AppData.Count;
    Show(&AppData.Self); /* control: reads Self and only prints it */
#elif VARIANT == 8
    AppData.Self = &AppData.Count;
    StashInt(&AppData.Self); /* keeps Self's value as an integer */
#elif VARIANT == 9
    StashCount(&AppData.Count); /* control: keeps Count's value */
#elif VARIANT == 10
    *(uint32 **)AppData.Bytes = &AppData.Count;
    StashBytes(AppData.Bytes); /* keeps the pointer's bytes as an integer */
#elif VARIANT == 11
    AppData.Self = &AppData.Count;
    ReadThrough(&AppData.Self);
#elif VARIANT == 12
    AppData.Self = &AppData.Count;
    IntToPtrHere(&AppData.Self);
#elif VARIANT == 13
    AppData.Self = &AppData.Count;
    ToHelper(&AppData.Self);
#elif VARIANT == 14
    AppData.Self = &AppData.Count;
    ToPrinter(&AppData.Self); /* control: only printed, in a function of the callee's module */
#elif VARIANT == 15
    AppData.Self = &AppData.Count;
    (void)GiveBack(&AppData.Self);
#elif VARIANT == 16
    AppData.Self = &AppData.Count;
    LibCopy(&AppData.Self);
#elif VARIANT == 17
    AppData.Box.Ptr = &AppData.Count;
    UnseenBox(&AppData.Box); /* no code in the build; Box's type has a pointer */
#elif VARIANT == 18
    *(uint32 **)AppData.Bytes = &AppData.Count;
    UnseenBytes(AppData.Bytes); /* no code in the build; Bytes holds a pointer into the object */
#elif VARIANT == 19
    AppData.Self = &AppData.Count;
    VecPeek(&AppData.Self);
#elif VARIANT == 20
    AppData.Self = &AppData.Count;
    AggPeek(&AppData.Self);
#elif VARIANT == 21
    AppData.Self = &AppData.Count;
    AggKeep(&AppData.Self);
#elif VARIANT == 22
    memcpy(AppData.Bytes, &KeepQ, sizeof(KeepQ));
    StashBytes(AppData.Bytes); /* the address copied in from a constant, kept as an integer */
#elif VARIANT == 23
    memcpy(AppData.Bytes, &KeepT[1], sizeof(KeepT[1]));
    StashBytes(AppData.Bytes); /* the same from a row of a constant table */
#elif VARIANT == 24
    memcpy(AppData.Bytes, &KeepT[Row], sizeof(KeepT[0]));
    UnseenBytes(AppData.Bytes); /* a row not known; no code in the build */
#elif VARIANT == 25
    memcpy(AppData.Bytes, &KeepT[0], sizeof(KeepT[0]));
    StashBytes(AppData.Bytes); /* control: the row copied holds no pointer */
#elif VARIANT == 26
    AppData.Self = &AppData.Count;
    ShowInt(&AppData.Self); /* control: Self's bytes read as an integer, only printed */
#elif VARIANT == 27
    ShowCount(&AppData.Count); /* control: Count's value, only printed */
#elif VARIANT == 28
    {
        uint32 *q = &AppData.Count;
        int     k;
        for (k = 0; k < 8; ++k)
            AppData.Bytes[k] = ((uint8 *)&q)[k]; /* the bytes of a local that keeps the address */
    }
    StashBytes(AppData.Bytes);
#elif VARIANT == 29
    {
        int k;
        for (k = 0; k < 8; ++k)
            AppData.Bytes[k] = ((const uint8 *)&KeepQ)[k]; /* the bytes of a constant pointer */
    }
    StashBytes(AppData.Bytes);
#elif VARIANT == 30
    {
        int k;
        for (k = 0; k < 8; ++k)
            AppData.Bytes[k] = Keep2.B[k]; /* control: bytes of another member than the pointer */
    }
    StashBytes(AppData.Bytes);
#elif VARIANT == 31
    {
        int k;
        for (k = 0; k < 8; ++k)
            AppData.Bytes[k] = ((uint8 *)&Keep2.P)[k]; /* the bytes of the pointer member */
    }
    StashBytes(AppData.Bytes);
#elif VARIANT == 35
    {
        extern unsigned long Stash;
        uint32 *q = &AppData.Count;
        int     k;
        for (k = 0; k < 8; ++k)
            ((uint8 *)&Stash)[k] = ((uint8 *)&q)[k]; /* into memory the other module sees */
    }
#elif VARIANT == 33 || VARIANT == 34
    AppData.Self = &AppData.Count;
    Look(&AppData.Self);
#elif VARIANT == 32
    {
        uint32 *q = &AppData.Count;
        int     k;
        for (k = 0; k < 8; ++k)
            CFE_EVS_SendEvent(1, 2, "%u", ((uint8 *)&q)[k]); /* a byte of the address to another module */
    }
#elif VARIANT == 36
    {
        int k;
        for (k = 0; k < 8; ++k)
            AppData.Bytes[k] = ((uint8 *)&AppData.Tbl[0].Fn)[k]; /* the bytes of the handler's address */
    }
    StashBytes(AppData.Bytes);
#elif VARIANT == 37
    *(unsigned long *)AppData.Bytes = *(unsigned long *)&AppData.Tbl[0].Fn; /* one integer read of it */
    StashBytes(AppData.Bytes);
#elif VARIANT == 38
    {
        int k;
        for (k = 0; k < 8; ++k)
            AppData.Bytes[k] = ((const uint8 *)&INIT[0].Fn)[k]; /* its bytes in the constant */
    }
    StashBytes(AppData.Bytes);
#elif VARIANT == 39
    {
        unsigned long t;
        memcpy(&t, &AppData.Tbl[0].Fn, sizeof(t)); /* copied into an integer local */
        *(unsigned long *)AppData.Bytes = t;
    }
    StashBytes(AppData.Bytes);
#elif VARIANT == 40
    AppData.Count = (uint32) * (unsigned long *)&AppData.Tbl[1].Fn; /* its low half into Count */
    StashCount(&AppData.Count);
#elif VARIANT == 41
    {
        uint8 Buf[8];
        int   k;
        for (k = 0; k < 8; ++k)
            Buf[k] = ((uint8 *)&AppData.Tbl[0].Fn)[k]; /* into a local buffer */
        StashBytes(Buf);
    }
#elif VARIANT == 42
    {
        extern unsigned long Stash;
        Stash = *(unsigned long *)&AppData.Tbl[0].Fn; /* into memory the other module sees */
    }
#elif VARIANT == 43
    *(double *)AppData.Bytes = *(double *)&AppData.Tbl[0].Fn; /* read as a floating value */
    StashBytes(AppData.Bytes);
#elif VARIANT == 44
    *(unsigned long *)AppData.Bytes = *(unsigned long *)&AppData.Tbl[0].Name; /* control: the name pointer */
    StashBytes(AppData.Bytes);
#elif VARIANT == 46
    {
        int k;
        for (k = 0; k < 4; ++k)
            ((uint8 *)&AppData.Count)[k] = ((uint8 *)&AppData.Tbl[0].Fn)[k]; /* a byte at an index not placed */
    }
    StashCount(&AppData.Count);
#elif VARIANT == 45
    AppData.Count = 5;
    *(uint32 *)AppData.Bytes = AppData.Count; /* control: a counter */
    StashBytes(AppData.Bytes);
#endif
    W = AppData.Tbl;
    for (i = 0; i < 2; ++i)
    {
        Dispatch(W);
        ++W;
    }
}
