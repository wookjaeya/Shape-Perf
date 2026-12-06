/* (t) a name written through a pointer read from some row of a wrapper array (Tbl[i].ResAddr, the loop
 * variable is unknown at the read) and read through the pointer of one constant row (Tbl[4].ResAddr):
 * the two cells may be one, so the write is a possible writer of the read. Two constant rows are two cells. */
#include <stddef.h>

#include "cfe_stub.h"

extern int32 CFE_SB_MessageStringGet(char *, const char *, const char *, size_t, size_t);

typedef struct
{
    uint32 Id;
    char   Name[16];
} Res_t;

typedef struct
{
    uint32 State;
    Res_t *ResAddr;
} Wrap_t;

static Wrap_t           Tbl[6];
static Res_t            Rows[6][2];
static CFE_TBL_Handle_t H;
static const char       SOURCE[16] = "OWNER.Any";

void InitAll(void)
{
    for (int i = 0; i < 6; ++i)
    {
        Tbl[i].ResAddr = Rows[i];
    }
}

void FillAll(void)
{
    for (int i = 0; i < 6; ++i)
    {
        Wrap_t *tw = &Tbl[i];
        CFE_SB_MessageStringGet(tw->ResAddr[0].Name, SOURCE, NULL, sizeof(tw->ResAddr[0].Name), sizeof(SOURCE));
    }
}

void FillThree(void)
{
    CFE_SB_MessageStringGet(Tbl[3].ResAddr[1].Name, "OWNER.Three", NULL, 16, 16);
}

void Reader(void)
{
    CFE_TBL_Share(&H, Tbl[4].ResAddr[0].Name);
    CFE_TBL_Share(&H, Tbl[4].ResAddr[1].Name);
    CFE_TBL_Share(&H, Tbl[3].ResAddr[1].Name);
}

/* a writer through one constant cell (Tbl[2].ResAddr) at a variable row below it, read through some cell
 * (Tbl[k].ResAddr): a possible writer, without the destination path of a row-exact writer */
void FillTwo(void)
{
    for (int j = 0; j < 2; ++j)
    {
        CFE_SB_MessageStringGet(Tbl[2].ResAddr[j].Name, "OWNER.Two", NULL, 16, 16);
    }
}

void ReaderAny(int k)
{
    CFE_TBL_Share(&H, Tbl[k].ResAddr[1].Name);
}
