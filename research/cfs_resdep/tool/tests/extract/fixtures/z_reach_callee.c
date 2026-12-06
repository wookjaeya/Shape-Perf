/* (z) the other module of the build for z_reach_base.c */
#include "cfe_stub.h"
#include "z_reach_types.h"

typedef unsigned long uintptr;

static uint32 *Saved;
static void    Evil(Wrap_t *W)
{
    (void)W;
}
static void Bad(uint32 *C)
{
    App_t *A      = (App_t *)((char *)C - 4);
    A->Tbl[0].Fn = Evil;
}
void Keep(uint32 *C)
{
    Saved = C;
}
void Later(void)
{
    App_t *A      = (App_t *)((char *)Saved - 4);
    A->Tbl[0].Fn = Evil;
}
void ViaInt(uint32 *C)
{
    App_t *A      = (App_t *)((uintptr)C - 4);
    A->Tbl[0].Fn = Evil;
}
void VarOff(uint32 *C, long off)
{
    App_t *A      = (App_t *)((char *)C - off);
    A->Tbl[0].Fn = Evil;
}
static void (*Hook)(uint32 *) = Bad;
void ViaFnPtr(uint32 *C)
{
    Hook(C);
}
void Fill(uint8 *p, unsigned long n)
{
    unsigned long i;
    for (i = 0; i < n; ++i)
    {
        p[i] = 0x41;
    }
}
void Third(uint32 *C);
void ViaThird(uint32 *C)
{
    Third(C);
}
void Loop(uint32 *C, int n)
{
    int i;
    for (i = 0; i < n; ++i)
    {
        C[i] = 0;
    }
}
void RetCopy(uint32 *C)
{
    char  *p = strncpy((char *)C, "x", 1); /* returns its first argument */
    App_t *A = (App_t *)(p - 4);
    A->Tbl[0].Fn = Evil;
}
static char Anchor[1];
void        Rebase(uint32 *C)
{
    long   d = (char *)C - Anchor; /* rebuilt from another pointer */
    App_t *A = (App_t *)(Anchor + d - 4);
    A->Tbl[0].Fn = Evil;
}
void ExtFill(uint32 *C); /* no module of the build defines it */
void NoCode(uint32 *C)
{
    ExtFill(C);
}
void Span(uint32 *C)
{
    uint32 *E = C + 1; /* a distance between two pointers from the parameter */
    long    n = (char *)E - (char *)C;
    *C        = (uint32)n;
}
int  Pick;
void Mixed(uint32 *C)
{
    char *q = Pick ? (char *)C : Anchor; /* the parameter or another pointer */
    long  d = (char *)C - q;
    App_t *A = (App_t *)(Anchor + d - 4);
    A->Tbl[0].Fn = Evil;
}
