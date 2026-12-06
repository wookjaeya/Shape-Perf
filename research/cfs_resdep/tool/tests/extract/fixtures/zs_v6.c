/* (zs) the call through the table that zs_table.c (another module) fills: not bound (design.md 3.12) */
#include "cfe_stub.h"
#include "zs_types.h"

static void Dispatch(Wrap_t *W)
{
    if (W->Fn)
    {
        W->Fn(W);
    }
}
void ShapeMain(void)
{
    int i;
    InitTable();
    for (i = 0; i < 2; ++i)
    {
        Dispatch(&AppData.Tbl[i]);
    }
}
