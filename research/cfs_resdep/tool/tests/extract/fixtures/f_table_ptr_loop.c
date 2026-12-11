/* (f) a table address obtained through an out-argument; a loop reads TblPtr[i].Name and shares it. */
#include "cfe_stub.h"

#define NUM_ENTRIES 4

typedef struct
{
    uint16 State;
    char   Name[40];
} Entry_t;

static struct
{
    uint32           Pad;
    CFE_TBL_Handle_t TblHandle;
    Entry_t *        TblPtr;
    CFE_TBL_Handle_t Shared[NUM_ENTRIES];
} G;

void Init(void)
{
    CFE_TBL_Register(&G.TblHandle, "DefTbl", sizeof(Entry_t) * NUM_ENTRIES, 0, 0);
    CFE_TBL_GetAddress((void **)&G.TblPtr, G.TblHandle);
}

void ShareAll(void)
{
    int i;

    for (i = 0; i < NUM_ENTRIES; i++)
    {
        const char *name = G.TblPtr[i].Name;

        CFE_TBL_Share(&G.Shared[i], name);
    }
}
