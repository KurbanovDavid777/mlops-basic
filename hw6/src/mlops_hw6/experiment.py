"""One training configuration: everything a run needs, built from its settings."""

from dataclasses import dataclass

import torch
from torch.utils.data import DataLoader

from mlops_hw6.data import make_dataloader, make_synthetic_dataset, split_dataset
from mlops_hw6.model import MLPClassifier

N_FEATURES = 8
N_CLASSES = 3
N_SAMPLES = 256
NOISE = 2.5  # the blobs overlap, so the settings actually matter


@dataclass
class Setup:
    """Model and loaders of one training configuration."""

    model: MLPClassifier
    train_loader: DataLoader  # shuffled, for the optimizer steps
    train_eval_loader: DataLoader  # fixed order, for accuracy on the train set
    val_loader: DataLoader


def build(settings: dict, n_samples: int = N_SAMPLES) -> Setup:
    """Create the dataset and the model defined by the settings."""
    torch.manual_seed(settings["seed"])
    dataset = make_synthetic_dataset(
        n_samples=n_samples, n_features=N_FEATURES, n_classes=N_CLASSES, noise=NOISE
    )
    train_set, val_set = split_dataset(dataset)
    # Evaluating on a shuffled loader would consume its generator and change the
    # batch order of the next epochs, so train accuracy uses a fixed order.
    return Setup(
        model=MLPClassifier(
            in_features=N_FEATURES,
            hidden_dim=settings["hidden_dim"],
            num_classes=N_CLASSES,
            num_blocks=settings["num_blocks"],
        ),
        train_loader=make_dataloader(
            train_set, batch_size=settings["batch_size"], seed=settings["seed"]
        ),
        train_eval_loader=make_dataloader(
            train_set, batch_size=settings["batch_size"], shuffle=False
        ),
        val_loader=make_dataloader(val_set, shuffle=False),
    )
