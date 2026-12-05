/* (zcu) the handlers held in a union whose other member is an array of pointer-wide integers (C's type rule,
 * design.md 5): a 16-bit read at an address the analysis does not place may read them, since a union member read
 * after another was stored gives its bytes. VARIANT 1: the global is initialized through the union's second
 * member, which gives it an IR type without a name; 2: through the first member (a named IR union type). Both are
 * not bound. Control (3): the handlers in a structure without a union (bound, the read recorded). */
#include "cfe_stub.h"
typedef unsigned long uintptr;
typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;
#if VARIANT == 1
typedef union
{
    uintptr W[2];
    Wrap_t  P;
} Cell_t;
#elif VARIANT == 2
typedef union
{
    Wrap_t  P;
    uintptr W[2];
} Cell_t;
#else
typedef struct
{
    Wrap_t P;
} Cell_t;
#endif
static CFE_TBL_Handle_t H;
static void             HandA(Wrap_t *W)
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
typedef struct
{
    Cell_t  Tbl[2];
    uint16 *Cursor;
} UApp_t;
UApp_t         UApp = {.Tbl = {{.P = {"OWNER.A", HandA}}, {.P = {"OWNER.B", HandB}}}};
extern uintptr Stash;        /* zc_callee.c */
extern uint16 *Somewhere16; /* zc_callee.c */
int            Row;
void           Dispatch(Wrap_t *W)
{
    if (W->Fn)
        W->Fn(W);
}
void Setup(void)
{
    int i;
    UApp.Cursor = Somewhere16 + Row;
    Stash       = *UApp.Cursor; /* a 16-bit read the analysis does not place */
    for (i = 0; i < 2; ++i)
        Dispatch(&UApp.Tbl[i].P);
}
