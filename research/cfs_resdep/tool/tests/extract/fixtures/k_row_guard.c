/* (k) guards on rows of a table: which row a guard reads and which row the key comes from.
   The index variable of a variable index step is kept so that both can be known to be one row. */
#include "cfe_stub.h"

#define NUM_ROWS 4

typedef struct
{
    char   Name[40];
    uint16 State;
    char   Sem[20];
    int16  Level;
    uint32 Rate;
} Row_t;

typedef struct
{
    uint32 Rate;
    uint32 Count;
} Local_t;

static struct
{
    CFE_TBL_Handle_t TblHandle;
    Row_t *          TblPtr;
    Local_t          Local[NUM_ROWS];
    CFE_TBL_Handle_t Shared[NUM_ROWS];
} G;

void Setup(void)
{
    CFE_TBL_Register(&G.TblHandle, "Rows", sizeof(Row_t) * NUM_ROWS, 0, 0);
    CFE_TBL_GetAddress((void **)&G.TblPtr, G.TblHandle);
}

/* key and guard read the same row through the same index */
void SameIndex(void)
{
    unsigned int i;

    for (i = 0; i < NUM_ROWS; i++)
    {
        if (G.TblPtr[i].State == 1)
        {
            CFE_TBL_Share(&G.Shared[i], G.TblPtr[i].Name);
        }
    }
}

/* the guard reads the first byte of a name array, and a signed member */
void FirstByte(void)
{
    int i;

    for (i = 0; i < NUM_ROWS; i++)
    {
        if (G.TblPtr[i].Sem[0])
        {
            if (G.TblPtr[i].Level < 0)
            {
                CFE_TBL_Share(&G.Shared[i], G.TblPtr[i].Name);
            }
        }
    }
}

/* the guard reads another row than the key */
void OtherIndex(void)
{
    int i;

    for (i = 0; i < NUM_ROWS - 1; i++)
    {
        if (G.TblPtr[i + 1].State == 1)
        {
            CFE_TBL_Share(&G.Shared[i], G.TblPtr[i].Name);
        }
    }
}

/* the guard tests a value that was read in the iteration before */
void Carried(void)
{
    int    i;
    uint16 last = 0;

    for (i = 0; i < NUM_ROWS; i++)
    {
        if (last == 1)
        {
            CFE_TBL_Share(&G.Shared[i], G.TblPtr[i].Name);
        }
        last = G.TblPtr[i].State;
    }
}

/* a copy of a row member, row by row, and a guard on the copy in another function */
void CopyRates(void)
{
    int i;

    for (i = 0; i < NUM_ROWS; i++)
    {
        G.Local[i].Rate = G.TblPtr[i].Rate;
    }
}

void UseCopy(void)
{
    int k;

    for (k = 0; k < NUM_ROWS; k++)
    {
        if (G.Local[k].Rate != 0)
        {
            CFE_TBL_Share(&G.Shared[k], G.TblPtr[k].Name);
        }
    }
}

/* a switch on a row member, and a cast that cuts the value */
void Switch(void)
{
    int i;

    for (i = 0; i < NUM_ROWS; i++)
    {
        switch (G.TblPtr[i].State)
        {
            case 1:
            case 3:
                if ((uint8)G.TblPtr[i].Rate == 2)
                {
                    CFE_TBL_Share(&G.Shared[i], G.TblPtr[i].Name);
                }
                break;
            default:
                break;
        }
    }
}

/* the row comes in as a parameter of an internal function */
static void ShareRow(const Row_t *Row, CFE_TBL_Handle_t *Handle)
{
    if (Row->State == 1)
    {
        CFE_TBL_Share(Handle, Row->Name);
    }
}

void ByParameter(void)
{
    int i;

    for (i = 0; i < NUM_ROWS; i++)
    {
        ShareRow(&G.TblPtr[i], &G.Shared[i]);
    }
}
