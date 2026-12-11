/* A name passed down a chain of static wrappers; used for the depth bound. */
#include "cfe_stub.h"

static osal_id_t QueueId;

static int32 Level3(const char *name)
{
    return OS_QueueCreate(&QueueId, name, 1, 4, 0);
}

static int32 Level2(const char *name)
{
    return Level3(name);
}

static int32 Level1(const char *name)
{
    return Level2(name);
}

int32 Start(void)
{
    return Level1("DEEP_QUEUE");
}
