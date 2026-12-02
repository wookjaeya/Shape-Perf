/* (d) a message id wrapped by static inline functions and passed to a subscribe call. */
#include "cfe_stub.h"

#define APP_CMD_MID      0x1882
#define APP_HK_TOPICID   0x83
#define CMD_MID_BASE     0x1800

static CFE_SB_PipeId_t Pipe;

static inline uint32 TopicToMidValue(uint16 TopicId)
{
    return CMD_MID_BASE | TopicId;
}

void Init(void)
{
    CFE_SB_CreatePipe(&Pipe, 8, "APP_PIPE");
    CFE_SB_Subscribe(CFE_SB_ValueToMsgId(APP_CMD_MID), Pipe);
    CFE_SB_Subscribe(CFE_SB_ValueToMsgId(TopicToMidValue(APP_HK_TOPICID)), Pipe);
}
