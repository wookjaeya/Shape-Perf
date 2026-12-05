/* (y) the other module for y_closed_taken.c: keeps the dispatcher it is given and calls it with its own table */
typedef struct Wrap
{
    const char *Name;
    void (*Fn)(struct Wrap *W);
} Wrap_t;

static void (*Saved)(Wrap_t *);
static void Evil(Wrap_t *W)
{
    (void)W;
}
static Wrap_t Mine = {"EVIL.X", Evil};

void RegisterCb(void (*cb)(Wrap_t *))
{
    Saved = cb;
}
void Fire(void)
{
    Saved(&Mine);
}
