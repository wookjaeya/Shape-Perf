/* (zs) types shared by zs_table.c and zs_v6.c */
typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;
typedef struct
{
    uint32 Count;
    Wrap_t Tbl[2];
} App_t;
extern App_t AppData;
void         InitTable(void);
