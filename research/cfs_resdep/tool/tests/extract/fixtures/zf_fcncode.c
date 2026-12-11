/* (zf) command codes written before sends (design.md 3.14): the calls of CFE_MSG_SetFcnCode are listed with the
   values of their message and code arguments, their guards and loops; nothing else of the facts changes. */
#include "cfe_stub.h"

#define APP_CMD_MID 0x1880

typedef struct
{
    uint8  Header[8];
    uint32 Arg;
} APP_Cmd_t;

CFE_Status_t CFE_MSG_SetFcnCode(void *MsgPtr, uint16 FcnCode);

static uint16 Codes[4] = {1, 2, 3, 4};

int32 SendTwo(void)
{
    APP_Cmd_t    Cmd;
    CFE_Status_t Status;

    CFE_MSG_Init(&Cmd, CFE_SB_ValueToMsgId(APP_CMD_MID), sizeof(Cmd));
    CFE_MSG_SetFcnCode(&Cmd, 9);
    Status = CFE_SB_TransmitMsg(&Cmd, 1);
    if (Status != CFE_SUCCESS)
    {
        return Status;
    }
    CFE_MSG_SetFcnCode(&Cmd, 11);
    return CFE_SB_TransmitMsg(&Cmd, 1);
}

void SendEach(void)
{
    APP_Cmd_t Cmd;
    int       i;

    for (i = 0; i < 4; i++)
    {
        CFE_MSG_Init(&Cmd, CFE_SB_ValueToMsgId(APP_CMD_MID), sizeof(Cmd));
        CFE_MSG_SetFcnCode(&Cmd, Codes[i]);
        CFE_SB_TransmitMsg(&Cmd, 1);
    }
}
