/* (w) receiver-selected callbacks whose rows are not shown (design.md 3.12): the target is still bound, the
 * argument is not pinned, and the reason is counted. */
#include "cfe_stub.h"

static CFE_TBL_Handle_t H;

typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;

/* the pointer starts at row 1 and the counter at row 0: the copied rows are shifted, not the same row */
static void ShiftA(Wrap_t *W)
{
    CFE_TBL_Share(&H, W->Name);
}
static void ShiftB(Wrap_t *W)
{
    CFE_TBL_Share(&H, W->Name);
}
static const Wrap_t INIT1[2] = {{"OWNER.SA", ShiftA}, {"OWNER.SB", ShiftB}};
static Wrap_t       TBL1[3];
static void         Dispatch1(Wrap_t *W)
{
    W->Fn(W);
}
void Setup1(void)
{
    Wrap_t *W = &TBL1[1];
    int     i;
    for (i = 0; i < 2; ++i)
    {
        *W = INIT1[i];
        ++W;
    }
}
void Run1(int k)
{
    Dispatch1(&TBL1[k]);
}

/* the rows come from two run-time values */
static void TimeA(Wrap_t *W)
{
    CFE_TBL_Share(&H, W->Name);
}
static void TimeB(Wrap_t *W)
{
    CFE_TBL_Share(&H, W->Name);
}
static const Wrap_t INIT2[2] = {{"OWNER.TA", TimeA}, {"OWNER.TB", TimeB}};
static Wrap_t       TBL2[2];
static void         Dispatch2(Wrap_t *W)
{
    W->Fn(W);
}
void Load2(int k, int j)
{
    TBL2[k] = INIT2[j];
}
void Run2(int k)
{
    Dispatch2(&TBL2[k]);
}

/* the handler is stored into a row that is not known */
static void StoreA(Wrap_t *W)
{
    CFE_TBL_Share(&H, W->Name);
}
static Wrap_t TBL3[2] = {{"OWNER.UA", 0}, {"OWNER.UB", 0}};
static void   Dispatch3(Wrap_t *W)
{
    W->Fn(W);
}
void Set3(int k)
{
    TBL3[k].Fn = StoreA;
}
void Run3(int k)
{
    Dispatch3(&TBL3[k]);
}
