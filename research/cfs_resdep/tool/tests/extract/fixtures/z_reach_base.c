/* (z) the member-extent assumption against callees whose code reaches outside the member in ways the
 * summary of constant distances does not show (design.md 5). Module one of a build with z_reach_callee.c
 * and z_reach_third.c; VARIANT picks the call. Each callee, from the address of the counter, can step back
 * to the table of handlers. The summary of each is not complete (or shows the access): the assumption is not
 * applied (or violated), and the call through the table is not bound. Variant 11 is the control: its
 * callee stays in the counter, and the call is bound. */
#include "cfe_stub.h"
#include "z_reach_types.h"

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
App_t               AppData;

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
#if VARIANT == 1
    Keep(&AppData.Count); /* kept by the callee; another function steps back later */
#elif VARIANT == 2
    ViaInt(&AppData.Count); /* converted to an integer */
#elif VARIANT == 3
    VarOff(&AppData.Count, 4); /* moved by a distance given at run time */
#elif VARIANT == 4
    ViaFnPtr(&AppData.Count); /* passed on through a function pointer */
#elif VARIANT == 5
    Fill((uint8 *)&AppData, sizeof(AppData)); /* a byte loop from the start of the variable */
#elif VARIANT == 6
    ViaThird(&AppData.Count); /* passed on to a third module that steps back */
#elif VARIANT == 7
    Loop(&AppData.Count, 40); /* indexed past the member */
#elif VARIANT == 8
    RetCopy(&AppData.Count); /* steps back from the pointer a C library call returns */
#elif VARIANT == 9
    Rebase(&AppData.Count); /* rebuilds the address from its distance to a static of its module */
#elif VARIANT == 10
    NoCode(&AppData.Count); /* passed on to a function with no code in the build */
#elif VARIANT == 11
    Span(&AppData.Count); /* control: a distance inside the member, written into it */
#elif VARIANT == 12
    Mixed(&AppData.Count); /* a distance from a select that may be the parameter or a static */
#endif
    for (i = 0; i < 2; ++i)
    {
        *W = INIT[i];
        Dispatch(W);
        ++W;
    }
}
