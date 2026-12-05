/* Local declarations for the extractor fixtures. No real cFS header is used. */
#ifndef CFE_STUB_H
#define CFE_STUB_H

typedef signed char    int8;
typedef short          int16;
typedef int            int32;
typedef unsigned char  uint8;
typedef unsigned short uint16;
typedef unsigned int   uint32;

typedef int32 CFE_Status_t;
#define CFE_SUCCESS ((CFE_Status_t)0)

typedef int16 CFE_TBL_Handle_t;
typedef uint32 CFE_SB_PipeId_t;
typedef uint32 osal_id_t;

typedef struct
{
    uint32 Value;
} CFE_SB_MsgId_t;

typedef int32 (*CFE_TBL_CallbackFuncPtr_t)(void *TblPtr);

CFE_Status_t CFE_TBL_Register(CFE_TBL_Handle_t *TblHandlePtr, const char *Name, unsigned long Size,
                              uint16 TblOptionFlags, CFE_TBL_CallbackFuncPtr_t TblValidationFuncPtr);
CFE_Status_t CFE_TBL_Share(CFE_TBL_Handle_t *TblHandlePtr, const char *TblName);
CFE_Status_t CFE_TBL_GetAddress(void **TblPtr, CFE_TBL_Handle_t TblHandle);

CFE_Status_t CFE_SB_CreatePipe(CFE_SB_PipeId_t *PipeIdPtr, uint16 Depth, const char *PipeName);
CFE_Status_t CFE_SB_Subscribe(CFE_SB_MsgId_t MsgId, CFE_SB_PipeId_t PipeId);
CFE_Status_t CFE_MSG_Init(void *MsgPtr, CFE_SB_MsgId_t MsgId, unsigned long Size);
CFE_Status_t CFE_SB_TransmitMsg(const void *MsgPtr, _Bool IsOrigination);

int32 OS_QueueCreate(osal_id_t *queue_id, const char *queue_name, uint32 queue_depth, unsigned long data_size,
                     uint32 flags);
int32 OS_QueueGetIdByName(osal_id_t *queue_id, const char *queue_name);
int32 OS_TaskDelay(uint32 millisecond);

/* Application-level helpers of the examples, declared but not defined. */
int32 GetResourceID(uint32 *id, const char *name);
void  ProcessResource(uint32 id);
void  ProcessTable(CFE_TBL_Handle_t handle);

int   snprintf(char *str, unsigned long size, const char *format, ...);
CFE_Status_t CFE_EVS_SendEvent(uint16 EventID, uint16 EventType, const char *Spec, ...);
char *strncpy(char *dest, const char *src, unsigned long n);

static inline CFE_SB_MsgId_t CFE_SB_ValueToMsgId(uint32 MsgIdValue)
{
    CFE_SB_MsgId_t Result = {MsgIdValue};
    return Result;
}

#endif
