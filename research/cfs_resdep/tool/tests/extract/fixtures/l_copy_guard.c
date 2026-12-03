/* (l) stores that copy a table value: the guards of the store itself, whether the store runs whenever
   they hold, and the guards of a direct call to a function of the module. */
#include "cfe_stub.h"

#define NUM_ROWS 4

typedef struct
{
    char   Name[40];
    uint16 State;
    uint32 Rate;
} Row_t;

static struct
{
    CFE_TBL_Handle_t TblHandle;
    Row_t *          TblPtr;
    uint32           A[NUM_ROWS];
    uint32           B[NUM_ROWS];
    uint32           C[NUM_ROWS];
    uint32           D[NUM_ROWS];
    CFE_TBL_Handle_t Shared[NUM_ROWS];
} G;

/* the copy runs for every row whose State is 1: one loop that leaves through its header only */
void CopyEnabled(void)
{
    int i;

    for (i = 0; i < NUM_ROWS; i++)
    {
        if (G.TblPtr[i].State == 1)
        {
            G.A[i] = G.TblPtr[i].Rate;
        }
    }
}

/* the loop is left at the first row that is not enabled: a later row may never be reached */
void CopyUntil(void)
{
    int i;

    for (i = 0; i < NUM_ROWS; i++)
    {
        if (G.TblPtr[i].State != 1)
        {
            break;
        }
        G.B[i] = G.TblPtr[i].Rate;
    }
}

/* the store is behind `a || b`: no single branch dominates it */
void CopyEither(void)
{
    int i;

    for (i = 0; i < NUM_ROWS; i++)
    {
        if (G.TblPtr[i].State == 1 || G.TblPtr[i].Rate == 7)
        {
            G.C[i] = G.TblPtr[i].Rate;
        }
    }
}

/* an early return on the result of an API call lies between the entry and the loop */
int32 CopyAfterInit(void)
{
    int   i;
    int32 Status;

    Status = CFE_TBL_Register(&G.TblHandle, "Rows", sizeof(Row_t) * NUM_ROWS, 0, 0);
    if (Status != CFE_SUCCESS && Status != 5)
    {
        return Status;
    }
    CFE_TBL_GetAddress((void **)&G.TblPtr, G.TblHandle);
    for (i = 0; i < NUM_ROWS; i++)
    {
        G.D[i] = G.TblPtr[i].Rate;
    }
    return CFE_SUCCESS;
}

static void ShareRow(int k)
{
    CFE_TBL_Share(&G.Shared[k], G.TblPtr[k].Name);
}

void Use(void)
{
    int k;

    for (k = 0; k < NUM_ROWS; k++)
    {
        if (G.A[k] != 0 && G.B[k] != 0 && G.C[k] != 0)
        {
            if (G.D[k] != 0)
            {
                ShareRow(k);
            }
        }
    }
}
