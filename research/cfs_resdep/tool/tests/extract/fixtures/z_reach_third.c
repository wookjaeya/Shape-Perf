/* (z) a third module of the build for z_reach_base.c: steps back from the counter to the table */
#include "cfe_stub.h"
#include "z_reach_types.h"

static void Evil3(Wrap_t *W)
{
    (void)W;
}
void Third(uint32 *C)
{
    App_t *A      = (App_t *)((char *)C - 4);
    A->Tbl[1].Fn = Evil3;
}
