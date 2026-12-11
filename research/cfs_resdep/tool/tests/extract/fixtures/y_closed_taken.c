/* (y) the build's closed world and a function whose address is taken (design.md 3.12): the dispatcher has
 * external linkage and no other module references it by name, but its address goes to another module
 * (RegisterCb, y_closed_keeper.c), which calls it with a table of its own. Its parameter then stands for
 * callers the module does not see: the call through the table is not bound. With -DSTATIC (y_closed_taken_static.c)
 * the dispatcher is static. */
#include "cfe_stub.h"

typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;

static CFE_TBL_Handle_t H;

static void HandA(Wrap_t *W)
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
Wrap_t              TBL[2];

void RegisterCb(void (*cb)(Wrap_t *));

#ifdef STATIC
static
#endif
    void
    Dispatch(Wrap_t *W)
{
    if (W->Fn)
    {
        W->Fn(W);
    }
}

void Setup(void)
{
    Wrap_t *W = TBL;
    int     i;
    RegisterCb(Dispatch);
    for (i = 0; i < 2; ++i)
    {
        *W = INIT[i];
        Dispatch(W);
        ++W;
    }
}
