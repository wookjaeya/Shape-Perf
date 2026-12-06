/* (w) a call through a table that passes a row of the same table that is not shown to be the row the callee
 * was read from (another index): the handlers are bound but not pinned, and that is counted
 * (design.md 3.12). */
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

void Setup(int j)
{
    int i;
    for (i = 0; i < 2; ++i)
    {
        TBL[i] = INIT[i];
    }
    for (i = 0; i < 2; ++i)
    {
        TBL[i].Fn(&TBL[j]);
    }
}
