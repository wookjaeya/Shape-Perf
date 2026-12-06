/* (v) a pinned handler reads its row's table handle (design.md 3.12). The handle was written by a call in a
 * function that serves every row through one parameter: the call that wrote that row's cell had the parameter
 * at that row, so its key is that row's name (key_at), not the names of every row. */
#include "cfe_stub.h"

typedef struct Wrap
{
    const char      *Name;
    CFE_TBL_Handle_t Handle;
    void (*Fn)(struct Wrap *W);
} Wrap_t;

static void HandA(Wrap_t *W)
{
    void *P;
    CFE_TBL_GetAddress(&P, W->Handle);
}
static void HandB(Wrap_t *W)
{
    void *P;
    CFE_TBL_GetAddress(&P, W->Handle);
}

static const Wrap_t INIT[2] = {{"TblA", 0, HandA}, {"TblB", 0, HandB}};
static Wrap_t       TBL[2];

static void InitOne(Wrap_t *W)
{
    CFE_TBL_Register(&W->Handle, W->Name, 4, 0, 0);
}
static void Dispatch(Wrap_t *W)
{
    W->Fn(W);
}
void Setup(void)
{
    Wrap_t *W = TBL;
    int     i;
    for (i = 0; i < 2; ++i)
    {
        *W = INIT[i];
        InitOne(W);
        Dispatch(W);
        ++W;
    }
}
