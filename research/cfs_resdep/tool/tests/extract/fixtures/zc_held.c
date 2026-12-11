/* (zc) module one of a build with zc_callee.c and zc_strong.c: the address of HandC is kept in a cell of AppData,
 * and HandC is called through another object of the module (Other), whose call is bound only when the address of
 * HandC is shown not to leave the module (design.md 3.12). A pointer read from AppData at a variable row is kept
 * in another module's memory (Stash). The cell is not placed: a step by a byte index not constant (90) or a
 * constant subscript outside a one-element view after a variable row (91). Pass 4 does not index that cell where
 * the read is, so the read's value does not show the address; the read may still read it (not bound). Control:
 * a placed cell, whose read shows the address (92: not bound); a cell not placed that nothing reads back (93:
 * bound to HandC). */
#include "cfe_stub.h"
#include "zc_types.h"

static CFE_TBL_Handle_t H;
static void             HandC(Wrap_t *W)
{
    (void)W;
    CFE_TBL_Share(&H, "OWNER.C");
}
typedef void (*Fn_t)(Wrap_t *W);
App_t          AppData;
extern uintptr Stash; /* defined by another module of the build */
int            Row;
static Wrap_t  Other;

void Setup(void)
{
    Other.Fn = HandC;
    Other.Fn((Wrap_t *)0);
#if VARIANT == 90
    *(Fn_t *)((uint8 *)&AppData.Tbl[0] + Row) = HandC; /* a byte step inside a member that is not a byte array */
#elif VARIANT == 91
    (*(Fn_t(*)[1]) & AppData.Tbl[Row].Fn)[1] = HandC; /* outside the [1] view: row Row + 1's Name */
#elif VARIANT == 92
    AppData.Tbl[1].Fn = HandC;
#elif VARIANT == 93
    *(Fn_t *)((uint8 *)&AppData.Tbl[0] + Row) = HandC;
#endif
#if VARIANT != 93
    Stash = (uintptr)AppData.Tbl[Row].Fn; /* a pointer read at a variable row, kept in another module */
#endif
}
