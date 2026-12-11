/* (b) the queue name crosses a function boundary. */
#include "cfe_stub.h"

static osal_id_t QueueId;
static osal_id_t OtherQueueId;

/* All callers are in this file. */
static int32 CreateResource(const char *name)
{
    return OS_QueueCreate(&QueueId, name, 10, 64, 0);
}

/* May also be called from outside this file. */
int32 CreateSharedResource(const char *name, uint32 depth)
{
    return OS_QueueCreate(&OtherQueueId, name, depth, 64, 0);
}

int32 Init(void)
{
    int32 status = CreateResource("CONTROL_QUEUE");

    if (status == 0)
    {
        status = CreateSharedResource("TELEMETRY_QUEUE", 4);
    }
    return status;
}
