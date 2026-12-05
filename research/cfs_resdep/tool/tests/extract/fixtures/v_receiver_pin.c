/* (v) receiver-selected callbacks (design.md 3.12): a call `W->Fn(W)` reads its callee from the row its
 * argument points to. The rows are copied whole from a constant table whose rows hold a handler and a name
 * each; a pointer and a counter of the same loop advance together. Each handler is bound with the argument
 * pinned to the rows whose callee field holds it, and reads the name of those rows only. */
#include "cfe_stub.h"

char *strncpy(char *dst, const char *src, unsigned long n);

static CFE_TBL_Handle_t H;

typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;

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
/* two rows hold this handler: both rows, and both names (may) */
static void HandD(Wrap_t *W)
{
    char Buf[20];
    strncpy(Buf, W->Name, sizeof(Buf));
    CFE_TBL_Share(&H, Buf);
}

static const Wrap_t INIT[4] = {{"OWNER.A", HandA}, {"OWNER.B", HandB}, {"OWNER.D1", HandD}, {"OWNER.D2", HandD}};
static Wrap_t       TBL[4];

static void Dispatch(Wrap_t *W)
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
    for (i = 0; i < 4; ++i)
    {
        *W = INIT[i];
        Dispatch(W);
        ++W;
    }
}

void Run(int k)
{
    Dispatch(&TBL[k]);
}
