/* (z) types shared by z_reach_*.c */
typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;
typedef struct
{
    uint8  Raw[4];
    uint32 Count;
    Wrap_t Tbl[2];
} App_t;

/* functions of the other module (z_reach_callee.c) */
void    Keep(uint32 *C);
void    ViaInt(uint32 *C);
void    VarOff(uint32 *C, long off);
void    ViaFnPtr(uint32 *C);
void    Fill(uint8 *p, unsigned long n);
void    ViaThird(uint32 *C);
void    Loop(uint32 *C, int n);
void    RetCopy(uint32 *C);
void    Rebase(uint32 *C);
void    NoCode(uint32 *C);
void    Span(uint32 *C);
void    Mixed(uint32 *C);
