/* (zc) module one of a build with zc_callee.c, zc_strong.c and zc_sb.c (and zc_bits_callee.c for 133, 134): the
 * rows of AppData's table of handlers are copied from a constant table and called through, as in zc_base.c. The
 * call is bound and each handler pinned to its own row only when the handlers' addresses are shown not to leave
 * the module and every write that may hit the table is placed (design.md 3.12).
 * A structure laid over a cell of another type (a view the declared type of AppData does not reconcile) is placed
 * by its byte distance from AppData when the path is constant: row 1's handler written through element 1 of a
 * {pad[8]; row} view of Count (100), through the same view at a byte distance from AppData (101), through a view
 * of three pointers over row 0's handler cell (102): bound to the three handlers, the third pinned to row 1, as
 * the direct write (105). Row 1's handler read through the view of three pointers into another module's memory
 * (103): not bound. The view over a variable row's handler cell is not placed (104: counted, not bound).
 * A read through a view the declared type does not reconcile, at a variable index, is a read not placed: C's
 * type rule (design.md 5) takes a 64-bit integer read not to read the handlers' addresses in the table's pointer
 * cells, so kept in another module's memory it does not take them out (106: bound, the read relies on the rule).
 * The same read at a constant index is placed by its byte distance on row 0's handler cell (107: not bound).
 * An address one past the end of the table, kept in memory, is an address of the table too: a write through it
 * stepped back to row 1 (110: kept in an initializer, 111: by a store, 112: made by pointer arithmetic, 113:
 * through a local first) may hit the table: not bound. Controls: one past the end of Raw kept, Count written
 * through it (114: bound); one past the end of the table not kept (115: bound to the three, the third pinned to
 * row 1).
 * A pointer read through a pointer read back from memory is a read the analysis does not place: by C's type rule
 * a read of a pointer may read the handlers' addresses where the table holds them. Read and kept in another
 * module's memory (120: one past the end stepped back, 121: row 1, 122: row 0 stepped to row 1, 123: through a
 * local): not bound. Control: kept in the module only (124: bound).
 * A bit-field read at a place not placed (a variable byte distance from AppData): clang reads the field's storage
 * unit, taken as a character read whatever its width (130: 8-bit fields of a character type through a 64-bit
 * unit, 131: 16-bit fields): not bound. Control: a 16-bit integer read there (132: bound, the read relies on C's
 * type rule). A function of another module reads a bit-field of a character type from Self, which holds the
 * address of Count, through a 16-bit unit and keeps it (133: taken as bytes of the pointer, not applied, not
 * bound); control: a 16-bit integer read of Self kept (134: applied, bound).
 * A kept address of a member read back from memory and moved by a byte distance may be anywhere in the variable
 * (a character pointer may walk every byte of the object it points into, and that object may be the variable):
 * stepped back to the start of AppData (container_of) by a character pointer (140) or by integer arithmetic on
 * its integer (142, the form of `container_of` in CF), or forward out of Count (141), and row 1's handler
 * written through it: not bound. Controls: the kept address written inside its member only (143: bound); the
 * same step back from an address that is not kept (144: bound to the three, the third pinned to row 1). The
 * integer of a member's address moved by a distance and made a pointer again (145): not bound, for the same
 * reason. The moved pointer stored in a static and read back before the write (146), or its integer stored and
 * read back (147): the write's own address shows no step, but a moved pointer is in memory: not bound. The
 * integer of a member's address stored, read back as an integer, moved and stored again (148): an integer as
 * wide as a pointer read from memory may be a pointer's integer: not bound; a 32-bit counter incremented there is
 * not counted as a moved pointer. The same with pointer bytes that reach an integer without a conversion in the
 * module's code: a pointer stored in a union and read as its integer member (149), a pointer copied into an
 * integer by memcpy (150), the integer of a member address in a static initializer (151): not bound. */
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
static void HandC(Wrap_t *W)
{
    (void)W;
    CFE_TBL_Share(&H, "OTHER.C");
}
static const Wrap_t INIT[2] = {{"OWNER.A", HandA}, {"OWNER.B", HandB}};
App_t               AppData;
extern uintptr      Stash; /* defined by another module of the build */
int                 Row;
typedef void (*Fn_t)(Wrap_t *W);
static Wrap_t *Saved;
static Fn_t    Keep;
typedef struct
{
    uint8  pad[8];
    Wrap_t w;
} Pw8_t; /* a row after 8 bytes */
typedef struct
{
    void       *f0;
    const char *n1;
    Fn_t        f1;
} Over_t; /* three pointers: over a row's handler cell, f1 is the next row's handler */
typedef struct
{
    uint8 b0 : 8, b1 : 8, b2 : 8, b3 : 8, b4 : 8, b5 : 8, b6 : 8, b7 : 8;
} Bits8_t;
typedef struct
{
    uint16 h0 : 16, h1 : 16, h2 : 16, h3 : 16;
} Bits16_t;
#if VARIANT == 110
static Wrap_t *End = &AppData.Tbl[2]; /* one past the end of the table, in an initializer */
#endif
#if VARIANT == 114
static uint8 *EndB = &AppData.Raw[4]; /* one past the end of Raw: the start of Count */
#endif
#if VARIANT == 133 || VARIANT == 134
void KeepSelfBits(uint32 **P); /* zc_bits_callee.c */
void KeepSelfHalf(uint32 **P);
#endif
#if VARIANT >= 140 && VARIANT <= 148
static uintptr *KeptW; /* a kept address of a member */
static uint32  *KeptC;
#endif
#if VARIANT >= 146 && VARIANT <= 151
static App_t  *StashA; /* a moved pointer kept in memory */
static uintptr StashI; /* its integer kept in memory */
static uintptr StashJ;
static uint32  Count32;
#endif
#if VARIANT == 149
static union
{
    uintptr *P;
    uintptr  I;
} Pun; /* a pointer stored, read back as an integer */
#endif
#if VARIANT == 150
void          *memcpy(void *d, const void *s, unsigned long n);
static uintptr CopyI; /* the bytes of a pointer copied into an integer */
#endif
#if VARIANT == 151
static uintptr InitI = (uintptr)&AppData.Wide; /* the integer of a member address, in an initializer */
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
#if VARIANT == 100
    ((Pw8_t *)&AppData.Count)[1].w.Fn = HandC; /* view over a member of another type */
#elif VARIANT == 101
    ((Pw8_t *)((uint8 *)&AppData + __builtin_offsetof(App_t, Tbl) + sizeof(void *)))->w.Fn = HandC;
#elif VARIANT == 102
    ((Over_t *)&AppData.Tbl[0].Fn)->f1 = HandC;
#elif VARIANT == 103
    *(void **)Somewhere8 = (void *)((Over_t *)&AppData.Tbl[0].Fn)->f1;
#elif VARIANT == 104
    ((Over_t *)&AppData.Tbl[Row].Fn)->f1 = HandC; /* a variable row: not placed */
#elif VARIANT == 105
    AppData.Tbl[1].Fn = HandC;
#elif VARIANT == 106
    Stash = (*(uintptr (*)[8])&AppData.Tbl)[Row]; /* a view of eight integers over the table, a variable index */
#elif VARIANT == 107
    Stash = (*(uintptr (*)[8])&AppData.Tbl)[1];   /* the same at a constant index: row 0's handler cell */
#elif VARIANT == 110
    End[-1].Fn = HandC;
#elif VARIANT == 111
    Saved = &AppData.Tbl[2];
    Saved[-1].Fn = HandC;
#elif VARIANT == 112
    Saved = AppData.Tbl + 2;
    (Saved - 1)->Fn = HandC;
#elif VARIANT == 113
    {
        Wrap_t *e = &AppData.Tbl[2];
        Saved     = e;
        Saved[-1].Fn = HandC;
    }
#elif VARIANT == 114
    ((uint32 *)EndB)[0] = 5;
#elif VARIANT == 115
    {
        Wrap_t *e = &AppData.Tbl[2];
        e[-1].Fn  = HandC;
    }
#elif VARIANT == 120
    Saved = &AppData.Tbl[2];
    Stash = (uintptr)Saved[-1].Fn;
#elif VARIANT == 121
    Saved = &AppData.Tbl[1];
    Stash = (uintptr)Saved->Fn;
#elif VARIANT == 122
    Saved = &AppData.Tbl[0];
    Stash = (uintptr)Saved[1].Fn;
#elif VARIANT == 123
    Saved = &AppData.Tbl[1];
    {
        Fn_t f = Saved->Fn;
        Stash  = (uintptr)f;
    }
#elif VARIANT == 124
    Saved = &AppData.Tbl[1];
    Keep  = Saved->Fn;
#elif VARIANT == 130
    {
        const Bits8_t *bp = (const Bits8_t *)((const uint8 *)&AppData + Row);
        Somewhere8[0]     = bp->b0;
        Somewhere8[1]     = bp->b1;
        Somewhere8[2]     = bp->b2;
        Somewhere8[3]     = bp->b3;
        Somewhere8[4]     = bp->b4;
        Somewhere8[5]     = bp->b5;
        Somewhere8[6]     = bp->b6;
        Somewhere8[7]     = bp->b7;
    }
#elif VARIANT == 131
    {
        const Bits16_t *hp = (const Bits16_t *)((const uint8 *)&AppData + Row);
        Somewhere16[0]     = hp->h0;
        Somewhere16[1]     = hp->h1;
        Somewhere16[2]     = hp->h2;
        Somewhere16[3]     = hp->h3;
    }
#elif VARIANT == 132
    Somewhere16[0] = *(const uint16 *)((const uint8 *)&AppData + Row);
#elif VARIANT == 133
    AppData.Self = &AppData.Count;
    KeepSelfBits(&AppData.Self);
#elif VARIANT == 134
    AppData.Self = &AppData.Count;
    KeepSelfHalf(&AppData.Self);
#elif VARIANT == 140
    KeptW = &AppData.Wide;
    {
        App_t *A     = (App_t *)((uint8 *)KeptW - __builtin_offsetof(App_t, Wide)); /* container_of */
        A->Tbl[1].Fn = HandC;
    }
#elif VARIANT == 141
    KeptC = &AppData.Count;
    ((Wrap_t *)((uint8 *)KeptC + (__builtin_offsetof(App_t, Tbl) - __builtin_offsetof(App_t, Count))))[1].Fn = HandC;
#elif VARIANT == 142
    KeptW = &AppData.Wide;
    {
        App_t *A     = (App_t *)((uintptr)KeptW - __builtin_offsetof(App_t, Wide)); /* container_of by integers */
        A->Tbl[1].Fn = HandC;
    }
#elif VARIANT == 143
    KeptW  = &AppData.Wide;
    *KeptW = 7;
#elif VARIANT == 144
    {
        uintptr *L     = &AppData.Wide; /* not kept */
        App_t   *A     = (App_t *)((uint8 *)L - __builtin_offsetof(App_t, Wide));
        A->Tbl[1].Fn = HandC;
    }
#elif VARIANT == 145
    {
        App_t *A     = (App_t *)((uintptr)&AppData.Wide - Row); /* the integer of a member address, moved */
        A->Tbl[1].Fn = HandC;
    }
#elif VARIANT == 146
    KeptW             = &AppData.Wide;
    StashA            = (App_t *)((uint8 *)KeptW - __builtin_offsetof(App_t, Wide)); /* stored, read back */
    StashA->Tbl[1].Fn = HandC;
#elif VARIANT == 147
    KeptW                        = &AppData.Wide;
    StashI                       = (uintptr)((uint8 *)KeptW - __builtin_offsetof(App_t, Wide)); /* its integer */
    ((App_t *)StashI)->Tbl[1].Fn = HandC;
#elif VARIANT == 148
    StashI = (uintptr)&AppData.Wide;                    /* the integer of a member address, not moved */
    StashJ = StashI - __builtin_offsetof(App_t, Wide);  /* read back as an integer, moved, kept again */
    ++Count32;                                          /* narrower than a pointer: not an address */
    ((App_t *)StashJ)->Tbl[1].Fn = HandC;
#elif VARIANT == 149
    Pun.P                        = &AppData.Wide;                            /* a pointer stored */
    StashI                       = Pun.I - __builtin_offsetof(App_t, Wide); /* read as an integer, moved */
    ((App_t *)StashI)->Tbl[1].Fn = HandC;
#elif VARIANT == 150
    {
        uintptr *K = &AppData.Wide;
        memcpy(&CopyI, &K, sizeof K); /* the pointer's bytes copied into an integer */
    }
    StashI                       = CopyI - __builtin_offsetof(App_t, Wide); /* moved */
    ((App_t *)StashI)->Tbl[1].Fn = HandC;
#elif VARIANT == 151
    StashI                       = InitI - __builtin_offsetof(App_t, Wide); /* moved */
    ((App_t *)StashI)->Tbl[1].Fn = HandC;
#endif
    W = AppData.Tbl;
    for (i = 0; i < 2; ++i)
    {
        Dispatch(W);
        ++W;
    }
}
