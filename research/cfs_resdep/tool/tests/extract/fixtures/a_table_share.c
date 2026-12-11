/* (a) app B shares the table of app A by its full literal name. */
#include "cfe_stub.h"

CFE_Status_t APP_B_Init(void)
{
    CFE_TBL_Handle_t Handle;

    return CFE_TBL_Share(&Handle, "APP_A.Config");
}
