/* (n) countdowns of a value copied from a table: directly, through a second location, through a function,
 * through a pointer, and as one alternative of a value. */
#include "cfe_stub.h"

typedef struct
{
    char   Name[20];
    uint32 Rate;
} Row_t;

static struct
{
    CFE_TBL_Handle_t H;
    Row_t *          Tbl;
    uint32           Direct;
    uint32           ViaTemp;
    uint32           Tmp;
    uint32           ViaFn;
    uint32           ViaPtr;
    uint32           Swap;
    uint32           Kept;
    CFE_TBL_Handle_t S[8];
} G;

static uint32 Dec(uint32 v)
{
    return v - 1;
}

static void DecAt(uint32 *p)
{
    *p = *p - 1;
}

int32 Init(void)
{
    CFE_TBL_Register(&G.H, "Rows", sizeof(Row_t) * 2, 0, 0);
    CFE_TBL_GetAddress((void **)&G.Tbl, G.H);
    G.Direct  = G.Tbl[0].Rate;
    G.ViaTemp = G.Tbl[0].Rate;
    G.ViaFn   = G.Tbl[0].Rate;
    G.ViaPtr  = G.Tbl[0].Rate;
    G.Swap    = G.Tbl[0].Rate;
    G.Kept    = G.Tbl[0].Rate;
    return 0;
}

void Tick(void)
{
    G.Direct--;
    G.Tmp     = G.ViaTemp;
    G.ViaTemp = G.Tmp - 1;
    G.ViaFn   = Dec(G.ViaFn);
    DecAt(&G.ViaPtr);
    G.Swap = G.Swap ? G.Swap - 1 : G.Swap;
}

void Use(void)
{
    if (G.Direct != 0)
        CFE_TBL_Share(&G.S[0], "A.Direct");
    if (G.ViaTemp != 0)
        CFE_TBL_Share(&G.S[1], "A.ViaTemp");
    if (G.ViaFn != 0)
        CFE_TBL_Share(&G.S[2], "A.ViaFn");
    if (G.ViaPtr != 0)
        CFE_TBL_Share(&G.S[3], "A.ViaPtr");
    if (G.Swap != 0)
        CFE_TBL_Share(&G.S[4], "A.Swap");
    if (G.Kept != 0)
        CFE_TBL_Share(&G.S[5], "A.Kept");
}

void COUNT_Main(void)
{
    Init();
    for (;;)
    {
        Tick();
        Use();
    }
}
