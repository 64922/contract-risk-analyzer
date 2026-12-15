import pytest
import torch

from contract_nlp.macbert import batch_windows, encode_characters


def test_macbert_keeps_character_alignment_with_special_tokens_and_padding(tmp_path):
    from transformers import BertTokenizerFast

    vocab = tmp_path / "vocab.txt"
    vocab.write_text("[PAD]\n[UNK]\n[CLS]\n[SEP]\n[MASK]\n甲\na\n。\n", encoding="utf-8")
    tokenizer = BertTokenizerFast(vocab_file=str(vocab), do_lower_case=True)
    rows = [encode_characters(tokenizer, value) for value in ("甲 A𠮷。", "甲")]
    batch = batch_windows(tokenizer, rows, tags=[[1, 0, 0, 2, 0], [1]])

    assert batch.input_ids.tolist() == [[2, 5, 1, 6, 1, 7, 3], [2, 5, 3, 0, 0, 0, 0]]
    assert batch.attention_mask.tolist() == [[1] * 7, [1, 1, 1, 0, 0, 0, 0]]
    assert batch.character_mask.tolist() == [[True] * 5, [True, False, False, False, False]]
    assert torch.equal(batch.tags[batch.character_mask], torch.tensor([1, 0, 0, 2, 0, 1]))


@pytest.mark.parametrize("head", ["softmax", "crf"])
def test_macbert_artifact_reloads_an_entity_beyond_one_window(tmp_path, head):
    from transformers import BertConfig, BertModel, BertTokenizerFast

    from contract_nlp.data import BIO_LABELS
    from contract_nlp.macbert import MacBertPredictor, MacBertTagger, load_predictor, save_predictor

    vocab = tmp_path / "vocab.txt"
    vocab.write_text("[PAD]\n[UNK]\n[CLS]\n[SEP]\n[MASK]\n甲\n乙\n丙\n", encoding="utf-8")
    tokenizer = BertTokenizerFast(vocab_file=str(vocab))
    encoder = BertModel(BertConfig(vocab_size=8, hidden_size=4, num_hidden_layers=0,
                                   num_attention_heads=1, intermediate_size=8), add_pooling_layer=False)
    model = MacBertTagger(encoder, head)
    begin, inside = BIO_LABELS[1:3]
    with torch.no_grad():
        encoder.embeddings.position_embeddings.weight.zero_()
        encoder.embeddings.token_type_embeddings.weight.zero_()
        encoder.embeddings.word_embeddings.weight[5:8] = torch.eye(4)[:3]
        model.classifier.weight.zero_()
        model.classifier.bias.zero_()
        model.classifier.weight[BIO_LABELS.index(begin), 0] = 10
        model.classifier.weight[BIO_LABELS.index(inside), 1] = 10
        model.classifier.weight[0, 2] = 10
    predictor = MacBertPredictor(model.eval(), tokenizer, window_size=4, overlap=2, batch_size=2)
    run = tmp_path / "model"
    save_predictor(predictor, run)

    reloaded = load_predictor(run)
    assert reloaded.predict("丙甲乙乙乙乙乙丙", offset=10) == [
        {"label": begin[2:], "start": 11, "end": 17, "text": "甲乙乙乙乙乙"},
    ]
