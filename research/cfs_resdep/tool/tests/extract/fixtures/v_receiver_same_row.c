/* (v) a receiver-selected callback written T[i].Fn(&T[i]) (design.md 3.12): the argument's address is
 * computed apart from the callee's, by the same index over the same array. It is the receiver, and each
 * handler is pinned to its own row. */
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
static Wrap_t       TBL[2];

void Setup(void)
{
    int i;
    for (i = 0; i < 2; ++i)
    {
        TBL[i] = INIT[i];
    }
    for (i = 0; i < 2; ++i)
    {
        TBL[i].Fn(&TBL[i]);
    }
}
