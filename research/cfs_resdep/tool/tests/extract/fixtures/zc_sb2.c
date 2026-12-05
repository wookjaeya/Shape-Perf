/* (zc) another sending module for zc_base.c (G2, design.md 5): its CFE_SB_TransmitMsg copies as many bytes of the
 * message as the header gives, like zc_sb.c, but at a line that is not among the sites of copies_by_size in
 * apis_fixture.json: the model does not give that copy's length, so the summary stays incomplete. */
#include "cfe_stub.h"
#include "zc_types.h"

void *memcpy(void *dst, const void *src, unsigned long n);

static uint8 Out[64];
CFE_Status_t CFE_SB_TransmitMsg(const void *MsgPtr, _Bool IsOrigination)
{
    unsigned long Size = ((unsigned long)((const uint8 *)MsgPtr)[4] << 8 | ((const uint8 *)MsgPtr)[5]) + 7;
    if (Size <= sizeof(Out))
        memcpy(Out, MsgPtr, Size); /* not a site of the model */
    return 0;
}
