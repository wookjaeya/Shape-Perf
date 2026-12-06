/* (zs) the module that fills a table of handlers; the call through the table is in another module (zs_v6.c):
 * an indirect call in a module other than the one that fills the table is not bound (design.md 3.12, open
 * limits: the extraction is per module) */
#include "cfe_stub.h"
#include "zs_types.h"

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
App_t AppData;
void  InitTable(void)
{
    static const Wrap_t INIT[2] = {{"OWNER.TblA", HandA}, {"OWNER.TblB", HandB}};
    Wrap_t             *W       = AppData.Tbl;
    int                 i;
    for (i = 0; i < 2; ++i)
    {
        *W = INIT[i];
        ++W;
    }
}
