/* (j) a loop advances two pointers element by element: one over the rows of a table that
   CFE_TBL_GetAddress gave, one over a global array of message buffers (SCH_LAB_AppInit). */
#include "cfe_stub.h"

#define MAX_ENTRIES 8

typedef struct
{
    CFE_SB_MsgId_t MessageID;
    uint32         PacketRate;
} Config_t;

typedef struct
{
    uint32   Count;
    Config_t Config[MAX_ENTRIES];
} Table_t;

typedef struct
{
    struct
    {
        uint8 Msg[8];
    } CommandHeader;
    uint32                  PacketRate;
} State_t;

static struct
{
    State_t          State[MAX_ENTRIES];
    CFE_TBL_Handle_t TblHandle;
} G;

void Init(void)
{
    void           *TableAddr;
    const Config_t *ConfigEntry;
    State_t        *LocalStateEntry;
    int             i;

    CFE_TBL_GetAddress(&TableAddr, G.TblHandle);
    ConfigEntry     = ((const Table_t *)TableAddr)->Config;
    LocalStateEntry = G.State;
    for (i = 0; i < MAX_ENTRIES; i++)
    {
        if (ConfigEntry->PacketRate != 0)
        {
            CFE_MSG_Init(LocalStateEntry->CommandHeader.Msg, ConfigEntry->MessageID, sizeof(State_t));
        }
        ++ConfigEntry;
        ++LocalStateEntry;
    }
}

void Send(int k)
{
    CFE_SB_TransmitMsg(G.State[k].CommandHeader.Msg, 1);
}
