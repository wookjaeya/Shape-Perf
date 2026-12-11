/* (zc) row pinning when the callee field is the first field of a row: the cell of row 0's handler is at the
 * start of the row (and of the table, here at the start of its member), so its path stops above the row. Each
 * handler is pinned to its own row (the row is read from the cell's offset). */
#include "cfe_stub.h"

static CFE_TBL_Handle_t H;
typedef struct Wrap
{
    void (*Fn)(struct Wrap *W);
    const char *Name;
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
static const Wrap_t INIT[2] = {{HandA, "OWNER.A"}, {HandB, "OWNER.B"}};
typedef struct
{
    int    Pad;
    Wrap_t Tbl[2];
} AppF_t;
static AppF_t F;
static void CallHandler(Wrap_t *tw)
{
    if (tw->Fn)
        tw->Fn(tw);
}
void InitAll(void)
{
    Wrap_t *tw = F.Tbl;
    int     k;
    for (k = 0; k < 2; ++k)
    {
        *tw = INIT[k];
        ++tw;
    }
}
void Run(int k)
{
    if (k >= 0 && k < 2)
        CallHandler(&F.Tbl[k]);
}
