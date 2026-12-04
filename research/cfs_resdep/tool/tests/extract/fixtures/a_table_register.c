/* (a) app A registers a table; the name comes from a macro. */
#include "cfe_stub.h"

#define APP_A_CONFIG_TABLE_NAME "Config"

typedef struct
{
    uint32 Rate;
    char   Peer[16];
} APP_A_Config_t;

static CFE_TBL_Handle_t APP_A_ConfigHandle;

int32 APP_A_Validate(void *TblPtr)
{
    return 0;
}

CFE_Status_t APP_A_Init(void)
{
    return CFE_TBL_Register(&APP_A_ConfigHandle, APP_A_CONFIG_TABLE_NAME, sizeof(APP_A_Config_t), 0, APP_A_Validate);
}
