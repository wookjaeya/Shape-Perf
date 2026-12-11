/* (c) alias, id flow through an out-argument, and a success-path branch. */
#include "cfe_stub.h"

void Run(void)
{
    uint32           id;
    uint32           alias;
    CFE_TBL_Handle_t handle;
    CFE_Status_t     status;

    GetResourceID(&id, "CONFIG");
    alias = id;
    ProcessResource(alias);

    status = CFE_TBL_Share(&handle, "APP_A.Config");
    if (status == CFE_SUCCESS)
    {
        ProcessTable(handle);
    }
}
