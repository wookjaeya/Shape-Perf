/* (h) a lookup by name inside a retry loop. */
#include "cfe_stub.h"

#define MAX_TRIES 10

int32 WaitForQueue(osal_id_t *QueueIdPtr)
{
    int32 status;
    int   tries = 0;

    do
    {
        status = OS_QueueGetIdByName(QueueIdPtr, "CONTROL_QUEUE");
        if (status != 0)
        {
            OS_TaskDelay(100);
        }
        tries++;
    } while (status != 0 && tries < MAX_TRIES);

    return status;
}
