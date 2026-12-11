/* (x) a receiver-selected callback in a function that other modules may call (design.md 3.12): the
 * receiver can come from a caller the module does not see. Under the rule "module" the call is bound with
 * that alternative set aside, and the argument is not pinned. */
#include "cfe_stub.h"

static CFE_TBL_Handle_t H;

typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;

static void OutA(Wrap_t *W)
{
    CFE_TBL_Share(&H, W->Name);
}
static void OutB(Wrap_t *W)
{
    CFE_TBL_Share(&H, W->Name);
}
static const Wrap_t INIT[2] = {{"OWNER.XA", OutA}, {"OWNER.XB", OutB}};
static Wrap_t       TBL[2];

void DispatchExt(Wrap_t *W)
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
        ++W;
    }
}
void Run(int k)
{
    DispatchExt(&TBL[k]);
}
