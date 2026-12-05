/* (zc) types shared by zc_*.c: a module with a table of handlers whose rows are copied from a constant
 * table, and other modules of the build that receive members of its object */
typedef unsigned long uintptr;
typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;
typedef struct
{
    uint8  Hdr[6]; /* primary header: the size field is bytes 4-5 */
    uint8  Sec[6]; /* secondary header: time */
    uint32 Data[4];
} Pkt_t;
typedef struct
{
    Pkt_t   Pkt;     /* first member: a message */
    uint8   Raw[4];
    uint32  Count;
    uint32 *Self;    /* may hold the address of another member */
    Wrap_t  Tbl[2];
    uint8   Bytes[8];
    uintptr Wide;    /* an integer as wide as a pointer */
    uint16  Half;
    union
    {
        uint32 *P;
        uint32  W[2];
    } U;             /* a pointer and narrower integers over the same bytes */
    uint16 *Cursor;  /* pointers whose value the analysis does not place */
    uint8  *Cursor8;
    Pkt_t   Tlm;     /* a message that is not the first member */
} App_t;

/* functions of the other module (zc_callee.c) */
void PeekW(uint32 **P);
void TouchW(uint32 *C);
void TouchS(uint32 *C);
void TouchN(uint32 *C);
void ShowByval(uint32 *C);
void ShowPair(uint32 *C);
void KeepWide(uintptr *W);
void KeepHalf(uint16 *H);
void KeepUnionWord(uint32 *W);
CFE_Status_t   SendKeep(const void *MsgPtr);
void           StampMsg(void *MsgPtr);
void           ShowAddr(uint32 *C);
void           ShowAddrKept(uint32 *C);
void           ShowAddrParam(uint32 *C);
void           ShowAddrRead(uint32 *C);
void           ShowAddrString(uint32 *C);
extern uint16 *Somewhere16;
extern uint8  *Somewhere8;
