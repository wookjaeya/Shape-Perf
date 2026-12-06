/* (z) the member-extent assumption and addresses kept in memory (design.md 5), module one of a build with
 * z_member_callee.c. The message header of AppData (folded into the variable's address) goes to another
 * module, so that call's write is narrowed to the message. The address of AppData.Handle is kept in a local
 * array and the registration writes through it: that write is indexed under the array cell, not under
 * AppData, so AppData.Handle keeps the narrowed call as a writer of unknown extent; AppData.Other does not.
 * The same call may receive either of two variables: each address is recorded on its own. With DISTANCE
 * (z_member_kept_distance.c), the distance of Second from another global is kept: Second's address can be
 * rebuilt from that global, so its addresses in memory cannot be placed and the call is not narrowed for it.
 * With MIXED (z_member_kept_mixed.c), the other side of that distance is a select of a member of Second and
 * that global: the same. With PARAM (z_member_kept_param.c), the distance is taken in a function whose second
 * parameter receives a member of Second at one call and that global at another: the same. With HANDLER
 * (z_member_kept_handler.c), the other side is the parameter of a function whose address goes to another
 * module: the same, and the index is built again without taking that parameter as a pointer into Second. With
 * MOVED (z_member_kept_moved.c), a pointer read back from memory is moved back by a byte distance (container_of)
 * and written through: it may be anywhere in a variable whose addresses are kept (design.md 3.12), so the narrowed
 * call stays a writer of unknown extent on all of AppData past the message (AppData.Other too); Second, whose
 * addresses are not kept, is narrowed as before. */
#include "cfe_stub.h"

typedef struct
{
    uint32 Words[2];
} Hdr_t;
typedef struct
{
    Hdr_t  Hdr;
    uint32 Payload[4];
} Pkt_t;
typedef struct
{
    Pkt_t            Pkt;
    uint32           Count;
    CFE_TBL_Handle_t Handle;
    CFE_TBL_Handle_t Other;
} App_t;

void MsgInit(Hdr_t *H, unsigned long Size); /* z_member_callee.c */

App_t AppData;
App_t Second;

void Setup(int c)
{
    CFE_TBL_Handle_t *Ptrs[1] = {&AppData.Handle};
    int               i;
    MsgInit(c ? &AppData.Pkt.Hdr : &Second.Pkt.Hdr, sizeof(AppData.Pkt));
    for (i = 0; i < 1; ++i)
    {
        CFE_TBL_Register(Ptrs[i], "Tbl", 4, 0, 0);
    }
}

#ifdef DISTANCE
uint32 Other;
long   Gap;
void   Far(void)
{
    Gap = (char *)&Second - (char *)&Other;
}
#endif
#ifdef MIXED
uint32 Other;
long   Gap;
int    Pick;
void   Far(void)
{
    Gap = (char *)&Second - (Pick ? (char *)&Second.Count : (char *)&Other);
}
#endif
#ifdef PARAM
uint32      Other;
long        Gap, Gap2;
static long Dist(char *a, char *b)
{
    return a - b;
}
void Far(void)
{
    Gap  = Dist((char *)&Second, (char *)&Second.Count);
    Gap2 = Dist((char *)&Second, (char *)&Other);
}
#endif
#ifdef HANDLER
long        Gap;
void        Register(void (*Fn)(uint32 *P)); /* no module of the build defines it */
static void Handler(uint32 *P)
{
    Gap = (char *)&Second.Count - (char *)P;
}
void Far(void)
{
    Handler(&Second.Count);
    Register(Handler);
}
#endif

#ifdef MOVED
CFE_TBL_Handle_t *Back; /* set by another module */
void              Far(void)
{
    App_t *A = (App_t *)((char *)Back - __builtin_offsetof(App_t, Handle)); /* container_of */
    A->Count = 0;
}
#endif

void Use(void)
{
    void *p;
    CFE_TBL_GetAddress(&p, AppData.Handle);
    CFE_TBL_GetAddress(&p, AppData.Other);
    CFE_TBL_GetAddress(&p, Second.Handle);
}
