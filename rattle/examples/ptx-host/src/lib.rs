// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Zero-dependency PTX emitter and cross-platform CUDA Driver API host runner
//! for Rattle's GPU work.

pub mod cublas;
pub mod cuda_driver;
pub mod launch;
pub mod ptx;

#[cfg(test)]
mod tests;
