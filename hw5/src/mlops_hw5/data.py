"""Synthetic dataset and dataloader: Gaussian blobs, one blob per class."""

import torch
from torch.utils.data import DataLoader, TensorDataset


def make_synthetic_dataset(
    n_samples: int = 256,
    n_features: int = 8,
    n_classes: int = 3,
    seed: int = 0,
    noise: float = 0.5,
) -> TensorDataset:
    """Return ``n_samples`` points around ``n_classes`` random centers."""
    generator = torch.Generator().manual_seed(seed)
    centers = torch.randn(n_classes, n_features, generator=generator) * 3.0
    labels = torch.arange(n_samples) % n_classes
    jitter = torch.randn(n_samples, n_features, generator=generator) * noise
    return TensorDataset(centers[labels] + jitter, labels)


def split_dataset(
    dataset: TensorDataset, val_fraction: float = 0.2
) -> tuple[TensorDataset, TensorDataset]:
    """Split into a train and a validation part (the last ``val_fraction``)."""
    features, labels = dataset.tensors
    n_val = int(labels.numel() * val_fraction)
    train = TensorDataset(features[:-n_val], labels[:-n_val])
    val = TensorDataset(features[-n_val:], labels[-n_val:])
    return train, val


def make_dataloader(
    dataset: TensorDataset,
    batch_size: int = 32,
    shuffle: bool = True,
    seed: int = 0,
) -> DataLoader:
    """Wrap a dataset into a DataLoader with a seeded shuffling order."""
    generator = torch.Generator().manual_seed(seed)
    return DataLoader(
        dataset, batch_size=batch_size, shuffle=shuffle, generator=generator
    )
