/* (y) the build's closed world (design.md 3.12), module one of a build: a table of wrappers and its dispatcher
 * have external linkage, as in an application whose functions and globals are not static. When no other
 * module of the build references the table or the dispatcher, they count as internal: the call is resolved,
 * the handlers' addresses do not leave the module, and each handler is pinned to its row. Other modules of
 * the build: y_closed_other.c (references neither), y_closed_user.c (calls the dispatcher), y_closed_peek.c
 * (references the table). */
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

static const Wrap_t INIT[2] = {{"OWNER.A", HandA}, {"OWNER.B", HandB}};
Wrap_t              TBL[2];

void Dispatch(Wrap_t *W)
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
    for (i = 0; i < 2; ++i)
    {
        *W = INIT[i];
        Dispatch(W);
        ++W;
    }
}
