/* (z) the other module of the build for z_member_a.c: the functions that receive the members */
typedef unsigned int uint32;
typedef struct
{
    uint32 Words[2];
} Hdr_t;
typedef struct
{
    Hdr_t  Hdr;
    uint32 Payload[4];
} Pkt_t;
typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;
typedef struct
{
    Pkt_t  Pkt;
    uint32 Count;
    Wrap_t Tbl[2];
} App_t;

void *memset(void *s, int c, unsigned long n);

/* clears Size bytes from the header: the whole message when Size is the message's size */
void MsgInit(Hdr_t *H, unsigned long Size)
{
    memset(H, 0, Size);
    H->Words[0] = 1;
}
void Touch(uint32 *C)
{
    *C += 1;
}
void TakeWhole(App_t *A)
{
    A->Count = 0;
}
/* from the counter back to the variable that holds it: outside the member */
void Grab(uint32 *C)
{
    App_t *A      = (App_t *)((char *)C - __builtin_offsetof(App_t, Count));
    A->Tbl[0].Fn = 0;
}
/* takes any pointer and writes its first word */
void TouchAny(void *P)
{
    *(uint32 *)P = 0;
}
/* clears a number of bytes that the call does not give (a global's value): not summarised completely */
unsigned long Len;
void          TouchSome(uint32 *C)
{
    memset(C, 0, Len);
}
