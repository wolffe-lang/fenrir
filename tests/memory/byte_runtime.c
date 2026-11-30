/* Linked musl witness for the documented one-byte list boundary. */
typedef long Word;
extern void __wolf_rt_main_start(int argc, char **argv, char **envp);
/* spec/04-abi.md [abi.native.list.entries]: every entry that moves elements takes their size, elem. */
extern Word __wolf_rt_list32_new(Word elem);
extern void __wolf_rt_list32_push(Word list, Word elem, const void *src);
extern Word __wolf_rt_list32_read(Word list, Word index, Word elem, void *dst);
extern Word __wolf_rt_list32_write(Word list, Word index, Word elem, const void *src);
extern Word __wolf_rt_list32_pop(Word list, Word elem, void *dst);
extern Word __wolf_rt_list32_slice(Word list, Word low, Word high, Word elem);
extern Word __wolf_rt_list_len(Word list);
extern void __wolf_rt_list_clear(Word list);
extern void __wolf_rt_list32_reserve(Word list, Word count, Word elem);

int main(int argc, char **argv, char **envp) {
    __wolf_rt_main_start(argc, argv, envp);
    const Word values[4] = {0, 127, 128, 255};
    Word list = __wolf_rt_list32_new(1);
    for (Word i = 0; i < 4; ++i) __wolf_rt_list32_push(list, 1, &values[i]);
    if (__wolf_rt_list_len(list) != 4) return 10;
    for (Word i = 0; i < 4; ++i) {
        Word out = 0;
        if (__wolf_rt_list32_read(list, i, 1, &out) != 1 || out != values[i]) return 11;
    }
    Word sentinel = 0x01020304050607A5L;
    if (__wolf_rt_list32_read(list, 3, 1, &sentinel) != 1 || sentinel != 0x01020304050607FFL) return 12;
    Word slice = __wolf_rt_list32_slice(list, 1, 4, 1);
    if (__wolf_rt_list_len(slice) != 3) return 13;
    Word value = 128;
    if (__wolf_rt_list32_write(list, 0, 1, &value) != 1) return 14;
    value = 0;
    if (__wolf_rt_list32_read(list, 0, 1, &value) != 1 || value != 128) return 15;
    value = 0;
    if (__wolf_rt_list32_pop(slice, 1, &value) != 1 || value != 255) return 16;
    __wolf_rt_list_clear(list);
    if (__wolf_rt_list_len(list) != 0 || __wolf_rt_list_len(slice) != 2) return 17;
    value = 0x01020304050607A5L;
    if (__wolf_rt_list32_read(list, 0, 1, &value) != 0) return 18;
    __wolf_rt_list32_reserve(list, 256, 1);
    value = 255;
    __wolf_rt_list32_push(list, 1, &value);
    value = 0;
    if (__wolf_rt_list32_read(list, 0, 1, &value) != 1 || value != 255) return 19;
    return 0;
}
