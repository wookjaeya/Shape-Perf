/* (e) a message buffer is bound to an id by CFE_MSG_Init and sent later from the same global field. */
#include "cfe_stub.h"

#define APP_HK_TLM_MID 0x0883

typedef struct
{
    uint8  Header[16];
    uint32 Counter;
} APP_HkTlm_t;

static struct
{
    uint32      RunStatus;
    uint32      Count;
    APP_HkTlm_t Msg;
} G;

void Init(void)
{
    CFE_MSG_Init(&G.Msg, CFE_SB_ValueToMsgId(APP_HK_TLM_MID), sizeof(G.Msg));
}

void SendHk(void)
{
    G.Msg.Counter = G.Count;
    CFE_SB_TransmitMsg(&G.Msg, 1);
}
