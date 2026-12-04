/* (m) loops around a lookup by name: which loops are around the call, and which of them index the key. */
#include "cfe_stub.h"

#define NUM 4

typedef struct
{
    char   Name[20];
    uint32 Rate;
} Row_t;

static struct
{
    CFE_TBL_Handle_t H;
    Row_t *          Tbl;
    osal_id_t        Q[NUM];
    char             Buf[20];
} G;

extern void Prep(int);

/* a loop over the rows; an inner counted loop that is finished before the lookup */
void RowsWithInnerLoopBefore(void)
{
    int i, j;
    for (i = 0; i < NUM; i++)
    {
        for (j = 0; j < 3; j++)
        {
            Prep(j);
        }
        if (OS_QueueGetIdByName(&G.Q[i], G.Tbl[i].Name) != 0)
        {
            Prep(-1);
        }
    }
}

/* a loop over the rows; the name of the row is copied to a buffer first */
void RowsThroughABuffer(void)
{
    int i;
    for (i = 0; i < NUM; i++)
    {
        strncpy(G.Buf, G.Tbl[i].Name, sizeof(G.Buf));
        if (OS_QueueGetIdByName(&G.Q[i], G.Buf) != 0)
        {
            Prep(-1);
        }
    }
}

/* a retry of one name per row: do-while inside the row loop (its header tests no counter) */
void RowsWithRetry(void)
{
    int i, st, tries;
    for (i = 0; i < NUM; i++)
    {
        tries = 0;
        do
        {
            st = OS_QueueGetIdByName(&G.Q[i], G.Tbl[i].Name);
            tries++;
        } while (st != 0 && tries < 25);
    }
}

/* a retry of one name per row with a counted loop */
void RowsWithCountedRetry(void)
{
    int i, r;
    for (i = 0; i < NUM; i++)
    {
        for (r = 0; r < 25; r++)
        {
            if (OS_QueueGetIdByName(&G.Q[i], G.Tbl[i].Name) == 0)
            {
                break;
            }
            OS_TaskDelay(100);
        }
    }
}

/* a counted loop that ends before the row loop */
void AfterALoop(void)
{
    int j, i;
    for (j = 0; j < 3; j++)
    {
        Prep(j);
    }
    for (i = 0; i < NUM; i++)
    {
        if (OS_QueueGetIdByName(&G.Q[i], G.Tbl[i].Name) != 0)
        {
            Prep(-2);
        }
    }
}

/* a lookup outside every loop of its function, called from a loop of the caller */
static void One(int i)
{
    if (OS_QueueGetIdByName(&G.Q[i], G.Tbl[i].Name) != 0)
    {
        Prep(-3);
    }
}

void LOOPS_Main(void)
{
    int k;
    CFE_TBL_Register(&G.H, "Rows", sizeof(Row_t) * NUM, 0, 0);
    CFE_TBL_GetAddress((void **)&G.Tbl, G.H);
    RowsWithInnerLoopBefore();
    RowsThroughABuffer();
    RowsWithRetry();
    RowsWithCountedRetry();
    AfterALoop();
    for (k = 0; k < NUM; k++)
    {
        One(k);
    }
}
