/* (z) the escape judgment for pointers into the holding object that are kept in memory or returned
 * (design.md 3.12), module one of a build with z_member_callee.c. CASE picks the code:
 *   1: the address of the counter is kept in a static cell and read back for a call to another module:
 *      followed through the read, it is the counter (bound);
 *   2: the address of the table of handlers is kept and read back for that call: the handlers' addresses
 *      reach another module (not bound);
 *   3: the counter's address is returned by a function another module may call (z_member_caller.c):
 *      not bound;
 *   4: the distance of the table from a global that another module sees (z_member_rebuild.c) goes to
 *      that module, which can rebuild the table's address from the global: not bound;
 *   5: the distance of a row from the start of the table goes to that module: it carries no address
 *      (bound);
 *   6: the distance of the table from a select of the start of the table and that global goes to that
 *      module: the select may be the global, so not bound;
 *   7: the same with the select kept in a static cell and read back: not bound;
 *   8: the distance is taken in a function of the module whose second parameter receives the start of
 *      the table at one call and that global at another: not bound;
 *   9: each handler gives that module the distance of its own row from the start of the table: the row
 *      is the handler's parameter, whose only caller is the call through the table once it is bound
 *      (bound);
 *  10: the same, and the address of one handler also goes to another module: not bound, and the index is
 *      built again without taking the handlers' parameters as rows (pointer_distance_decided_again);
 *  11: as 9, and the counter goes to a function of another module whose code is not summarised
 *      completely: on the index that takes the handlers' parameters as rows the handlers escape through
 *      that call (the assumption is not applied); the index is built again, and the facts keep that
 *      refusal (member_extent.discarded_pass). */
#include "cfe_stub.h"

typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;
typedef struct
{
    uint32 Pad;
    uint32 Count;
    Wrap_t Tbl[2];
} App_t;

void Touch(uint32 *C); /* z_member_callee.c */
void TouchAny(void *P);
void TouchSome(uint32 *C);
void Move(long d); /* z_member_rebuild.c */
uint32 Shared;
int    Pick;

static CFE_TBL_Handle_t H;
#if CASE >= 9
extern App_t AppData;
#endif

static void HandA(Wrap_t *W)
{
    char Buf[20];
#if CASE >= 9
    Move(W - AppData.Tbl);
#endif
    strncpy(Buf, W->Name, sizeof(Buf));
    CFE_TBL_Share(&H, Buf);
}
static void HandB(Wrap_t *W)
{
    char Buf[20];
#if CASE >= 9
    Move(W - AppData.Tbl);
#endif
    strncpy(Buf, W->Name, sizeof(Buf));
    CFE_TBL_Share(&H, Buf);
}
static const Wrap_t INIT[2] = {{"OWNER.A", HandA}, {"OWNER.B", HandB}};
App_t               AppData;

#if CASE == 1
static uint32 *KeptCount = &AppData.Count;
#elif CASE == 2
static Wrap_t *KeptTbl = AppData.Tbl;
#endif

#if CASE == 8
static long Dist(char *a, char *b)
{
    return a - b;
}
#endif

uint32 *CountOf(void)
{
    return &AppData.Count;
}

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
#if CASE == 1
    Touch(KeptCount);
#elif CASE == 2
    TouchAny(KeptTbl);
#elif CASE == 3
    Touch(CountOf());
#elif CASE == 4
    Move((char *)&AppData.Tbl[0] - (char *)&Shared);
#elif CASE == 6
    Move((char *)&AppData.Tbl[0] - (Pick ? (char *)AppData.Tbl : (char *)&Shared));
#elif CASE == 7
    static char *Slot;
    Slot = Pick ? (char *)AppData.Tbl : (char *)&Shared;
    Move((char *)&AppData.Tbl[0] - Slot);
#elif CASE == 8
    Move(Dist((char *)&AppData.Tbl[1], (char *)AppData.Tbl));
    Move(Dist((char *)&AppData.Tbl[0], (char *)&Shared));
#elif CASE == 10
    TouchAny((void *)HandA);
#elif CASE == 11
    TouchSome(&AppData.Count);
#endif
    for (i = 0; i < 2; ++i)
    {
        *W = INIT[i];
        Dispatch(W);
#if CASE == 5
        Move(W - AppData.Tbl);
#endif
        ++W;
    }
}
